"""下書きの画面（Playwright）: 🤖 の列と、右端の列の hint_by_qwen（ComfyUI と muse は偽物）"""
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
    """右端の列（preview・hint_by_qwen）を開く（最初は「hint ▶」の幅に畳んである）"""
    page.locator("#gridHead th.side-folded .fold-side").click()
    expect(page.locator("#gridHead th.side-folded")).to_have_count(0)


def row(page, name):
    return page.locator(f'#gridBody tr[data-name="{name}"]')


def robot(page, name):
    """🤖: 上の32行から見本に"""
    return row(page, name).locator('.draft-btn[data-mode="near"]')


def marker(page, name):
    """🔖: 同じマークの行（単語①と複数★の両方 → 単語①だけ・複数★だけを同じ数ずつ → 単語① → 複数★ → 排他A）を先に、
    足りなければランダムに、合わせて32行から見本に"""
    return row(page, name).locator('.draft-btn[data-mode="mark"]')


def rewriter(page, name):
    """🔄: 🔖 と同じ見本で、入力のある欄も上書き"""
    return row(page, name).locator('.draft-btn[data-mode="overwrite"]')


def dice(page, name):
    """🎲: ほかの行からランダムに32行を選んで見本に"""
    return row(page, name).locator('.draft-btn[data-mode="random"]')


MODES = ["near", "mark", "overwrite", "random"]  # 🤖・🔖・🔄・🎲


def head_button(page, mode):
    """ツールバー2段目の、選んだ行に上から1行ずつ頼むボタン（📍の右）"""
    return page.locator(f'#draftBatch button[data-mode="{mode}"]')


def select(page, *names):
    """行を選ぶ（上の1行のトークン数のクリック。2行目からはCtrlで足す）"""
    for n, name in enumerate(names):
        row(page, name).locator("td.thumb .tokens").click(modifiers=["Control"] if n else [])


def test_draft_buttons_sit_right_of_the_tokens_above_the_thumbnail(page, project, comfyui_mode):
    # tokenと🤖の列は無く、サムネイルの欄の上の1行に「トークン数/上限 | 🤖🔖🔄🎲」（ボタンは横に並べる）。空いた幅（tokenの56pxと
    # 🤖の28px）は、actionの空けた16%と一緒に、girlからelseまでの畳んでいない列に等分する（1行がサムネイルより広い分は、
    # サムネイルの欄が使う）
    open_project(page)
    open_side(page)  # 右端の列を開く（畳んでいると、残りの幅も段落の列へ配るため）
    head = page.locator("#gridHead th")
    expect(head.nth(0)).to_contain_text("サムネイル")
    expect(head.nth(1)).to_have_text("マーク")
    expect(page.locator("td.meta, td.draft, th.draft-head")).to_have_count(0)
    expect(robot(page, ASK)).to_have_text("🤖")
    expect(marker(page, ASK)).to_have_text("🔖")
    expect(rewriter(page, ASK)).to_have_text("🔄")
    expect(dice(page, ASK)).to_have_text("🎲")
    line = row(page, ASK).locator("td.thumb .thumb-line")
    expect(line.locator(".tokens")).to_have_text(re.compile(r"^\d+/507$"))
    expect(line.locator(".thumb-sep")).to_have_text("|")
    boxes = [line.locator(".tokens").bounding_box(), line.locator(".thumb-sep").bounding_box(),
             *(button(page, ASK).bounding_box() for button in (robot, marker, rewriter, dice))]
    for left, right in pairwise(boxes):  # 左からトークン数・|・🤖・🔖・🔄・🎲を1行に
        assert right["x"] >= left["x"] + left["width"] - 0.5
        assert abs(right["y"] + right["height"] / 2 - (left["y"] + left["height"] / 2)) <= 3
    img = row(page, ASK).locator("td.thumb img").bounding_box()
    assert max(b["y"] + b["height"] for b in boxes) <= img["y"] + 0.5  # サムネイルの上
    width = "el => el.getBoundingClientRect().width"
    thumb = row(page, ASK).locator("td.thumb").evaluate(width)
    girl, guy = (row(page, ASK).locator(f'td.cell[data-section="{s}"]').evaluate(width) for s in ("girl", "guy"))
    action = row(page, ASK).locator('td.cell[data-section="action"]').evaluate(width)
    share = action / 0.84 - action  # actionの空けた16%（actionは元の幅の84%）
    assert abs(girl - guy) <= 1
    assert abs((girl - 220) + (guy - 220) + (thumb - (img["width"] + 13)) - (56 + 28 + share)) <= 2
    expect(dice(page, LAST)).to_be_enabled()  # ほかのキャプションのある行は31行


def test_a_line_wider_than_the_thumbnail_takes_its_overflow_from_the_spare(page, project, comfyui_mode):
    # pictureを畳んだまま開くと、サムネイルは既定の96pxで、上の1行（トークン数/上限 | 🤖🔖🔄🎲）の方が広い。サムネイルの欄は
    # 1行の幅に広がり、空いた幅（56 + 28px）からその分を引いた残りを、girlからelseまでの畳んでいない列に等分する（actionは
    # pictureが測れていないので220pxの84%で、空けた16%も一緒に配る）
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
    assert abs(action - 220 * 0.84) <= 0.5
    assert abs(girl - guy) <= 1
    assert abs((girl - 220) + (guy - 220) + (thumb - (img + 13)) - (56 + 28 + (220 - action))) <= 2  # actionの空けた分は、220pxから四捨五入したactionの幅を引いた残り


def test_buttons_fill_up_with_public_samples_when_short(page, project, comfyui_mode):
    # 選んだ32行のうち8行を見本に、残りの行からよく使う語句を渡す。見本（8行）が足りなくても押せる。
    # 足りない分は公開の例（映画の場面）で補う（title と、押したあとの知らせに出す）
    open_project(page)
    expect(robot(page, ASK)).to_have_attribute(
        "title", re.compile("上の 32 行を選び、8 行を見本に、残りの行からよく使う語句を渡す"))
    expect(robot(page, ASK)).not_to_have_attribute("title", re.compile("公開の例"))  # 上に32行
    expect(robot(page, "r10.png")).not_to_have_attribute("title", re.compile("公開の例"))  # 上に10行あれば足りる
    expect(robot(page, "r01.png")).to_be_enabled()  # 上は1行
    expect(robot(page, "r01.png")).to_have_attribute("title", re.compile("公開の例（映画の場面）を 7 行足す"))
    expect(marker(page, "r01.png")).to_have_attribute("title", re.compile("単語①と複数★の両方"))
    robot(page, "r01.png").click()
    expect(page.locator("#status")).to_contain_text("見本のうち 7 行は公開の例")


def test_draft_buttons_are_redrawn_when_a_caption_above_changes(page, project, comfyui_mode):
    # 上の行のキャプションが変わると、下の行の見本の数も変わるので、上の1行の🤖🔖🔄🎲を描き直す（titleの、公開の例で補う行の数）
    open_project(page)
    expect(robot(page, "r01.png")).to_have_attribute("title", re.compile("公開の例（映画の場面）を 7 行足す"))  # 上はr00の1行
    action = row(page, "r00.png").locator('td.cell[data-section="action"]')
    action.click()
    action.locator('textarea[data-key=""]').fill("girl waves.")  # actionが2行以下の行は見本にしない
    page.evaluate("document.activeElement.blur()")
    expect(robot(page, "r01.png")).to_have_attribute("title", re.compile("公開の例（映画の場面）を 8 行足す"))


def test_buttons_count_only_rows_with_enough_action(page, project, comfyui_mode):
    # actionの行（空行を除く）が2行以下の行は見本にしないので、titleの数にも入れない（上の3行のうち1行が2行だけ）
    project.write(project.row_index("r01.png"), "arms up.\nhead tilted.", section="action")
    project.save()
    open_project(page)
    expect(robot(page, "r03.png")).to_have_attribute(
        "title", re.compile(r"見本にできる行（actionが3行以上）が 2 行なので、公開の例（映画の場面）を 6 行足す"))
    expect(robot(page, "r09.png")).not_to_have_attribute("title", re.compile("公開の例"))  # 上に見本にできる行が8行


def test_dice_fills_with_samples_from_the_whole_project(page, project, comfyui_mode, comfy, monkeypatch):
    write_sample(project, SPARE, f"pose{SAMPLE_COUNT + 1}")
    project.save()
    monkeypatch.setattr(random, "sample", lambda population, k: list(population)[:k])  # 選ぶ順を表の並びにする
    open_project(page)
    dice(page, "r05.png").click()
    # r05のactionは書いてあるので、答えは空の欄（girlのclothes）に入る
    expect(row(page, "r05.png").locator('td.cell[data-section="girl"] .ln:not(.empty)')).to_have_text(
        ["looks: pose5", "clothes: red dress"])
    assert f"looks: pose{SAMPLE_COUNT + 1}" in comfy.prompts[0]["prompt"]["tg"]["inputs"]["prompt"]  # 下の行も選び、見本に入る


def test_robot_fills_empty_keys_and_hint_by_qwen_shows_the_answer(page, project, comfyui_mode):
    open_project(page)
    robot(page, ASK).click()
    girl = row(page, ASK).locator('td.cell[data-section="girl"] .ln:not(.empty)')
    expect(girl).to_have_text(["looks: standing", "clothes: red dress"])
    expect(row(page, ASK).locator('td.cell[data-section="action"] .ln')).to_have_text(["girl waves."])
    expect(page.locator("#status")).to_have_class("ok")
    expect(page.locator("#status")).to_contain_text("Qwenの答えはhint_by_qwenで見られます")

    open_side(page)
    side = page.locator('#gridHead .side-view[data-view="hint_by_qwen"]')
    expect(side).to_have_text("hint_by_qwen")
    expect(side).to_have_attribute("title", re.compile("^Qwenが返した文面"))
    side.click()  # hint が無いので preview / hint_by_qwen
    expect(row(page, ASK).locator("td.hint textarea")).to_have_value(ANSWER)
    expect(row(page, LAST).locator("td.hint textarea")).to_have_count(0)  # 答えの無い行は空


def test_muse_uses_the_same_buttons_and_names_the_answer_hint_by_muse(page, project, muse_mode, muse):
    # --museでは、同じ🤖🔖🔄🎲がmuseに頼む。見出し・ボタン・知らせはmuseと書き、答えの列の名前はhint_by_muse
    open_project(page)
    expect(page.locator("#gridHead th.thumb-head")).to_have_attribute("title", re.compile("🤖🔖🔄🎲: museで、その行の空の欄を下書きする"))
    expect(robot(page, ASK)).to_have_attribute("title", re.compile("^museで、この行の"))
    robot(page, ASK).click()
    girl = row(page, ASK).locator('td.cell[data-section="girl"] .ln:not(.empty)')
    expect(girl).to_have_text(["looks: standing", "clothes: red dress"])
    expect(page.locator("#status")).to_contain_text("museの答えはhint_by_museで見られます")
    open_side(page)
    side = page.locator('#gridHead .side-view[data-view="hint_by_qwen"]')
    expect(side).to_have_text("hint_by_muse")
    expect(side).to_have_attribute("title", re.compile("^museが返した文面"))
    side.click()
    expect(row(page, ASK).locator("td.hint textarea")).to_have_value(ANSWER)
    assert len(muse.requests) == 1


def test_rewriter_overwrites_fields_that_have_input(page, project, comfyui_mode):
    # 🔄 は入力のある欄も Qwen の答えで置き換える（🤖・🔖・🎲 は空の欄だけ）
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


def test_without_the_qwen_option_there_is_no_robot(page, project):
    open_project(page)
    expect(page.locator("#gridHead th", has_text="🤖")).to_have_count(0)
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
    robot(page, ASK).click()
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
    # 📍・💯の右に🤖・🔖・🔄・🎲を横に並べ、その右に⏹、右端に🧹。行を選んでいないときは押せない（⏹は頼んでいる間だけ押せる）
    open_project(page)
    buttons = page.locator("#draftBatch button")
    expect(buttons).to_have_text(["🤖", "🔖", "🔄", "🎲", "⏹", "🧹"])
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
    # 1行目に入れた行（actionが3行になった）も入る。ボタンの下に進み（終わると(終了：今/全部)）と、今選んでいる行（頼む行/選んだ行）
    comfy.answer = ANSWER3
    open_project(page)
    select(page, SPARE, ASK)  # 選んだ順ではなく、表の上から
    head_button(page, "near").click()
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
    head_button(page, "random").click()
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
    head_button(page, "mark").click()
    expect(page.locator("#status")).to_contain_text("out of memory")
    expect(page.locator("#draftProgress")).to_have_text("(終了：1/3) 3/3")
    expect(head_button(page, "mark")).to_be_enabled()  # 終わった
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
    head_button(page, "overwrite").click()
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
    """1秒長押し（押している間はボタンの中で帯が伸び、満タンで実行）"""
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
    # ⏹の右の🧹: 1秒長押しで、選んだ行（表示中。削除済みは除く）のキャプションを、全部の段落で消す。マークは残す。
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
    expect(page.locator("#status")).to_have_text("1秒長押しすると、選んだ行のキャプションを消します（マークは残ります）")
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
    robot(page, ASK).click()
    expect(page.locator("#status")).to_have_text(f"{ASK}をQwenが書いています…")
    select(page, "r03.png")
    hold(page, page.locator("#clearRowsButton"))
    expect(page.locator("#status")).to_have_text("Qwenが書き終わってから消してください")
    expect(girl_lines(page, "r03.png")).to_have_text(["looks: pose3"])
    held[0].continue_()
    expect(row(page, ASK).locator('td.cell[data-section="girl"] .ln:not(.empty)')).to_have_text(
        ["looks: standing", "clothes: red dress"])
