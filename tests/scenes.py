"""テスト用の入力: 映画の有名なシーン（pictag の入力の形。書き出すと Krea 2 のキャプションになる）

SCENES: {画像名: {段落: 入力}}。人物の段落は、同じ名前が2つあればA, Bを付けた名前（dog A, dog B）。
公開の見本（public_samples.py）から写したもの。見本は下書きへの効き方を見て直すので、テストの入力は分けて持つ
（見本を直しても、見本と関係ないテストの答えが変わらないように）
"""
from collections import Counter

from helpers import make_images
from subjects import base_name

FIXED = ("picture", "action")

SCENES = {
    # タイタニック: 船首で腕を広げる
    "titanic.png": {
        "picture": "place: ship bow, open ocean, sunset\nvibes: romantic, windy\nview: from side, third-person POV",
        "action": "girl spread arms, guy hold girl's waist from behind",
        "girl": "looks: standing, smile\nhead: red/long hair, eyes closed\nclothes: long dress, cardigan",
        "guy": "looks: standing\nclothes: white shirt, suspenders\nbody: blonde/short hair",
    },
    # ローマの休日: スクーターでローマの街を走る
    "roman_holiday.png": {
        "picture": "place: Rome street, old stone buildings, sunny day\nvibes: carefree, cheerful\nview: from front, third-person POV",
        "action": "girl ride scooter, guy sit behind girl",
        "girl": "looks: sitting, smile\nhead: black/short hair\nclothes: white blouse, long skirt, neckerchief",
        "guy": "looks: sitting\nclothes: suit, tie\nbody: black/short hair",
    },
    # ラ・ラ・ランド: 夕暮れの丘でダンス
    "lalaland.png": {
        "picture": "place: hilltop, city lights, dusk\nvibes: romantic, dreamy\nview: from side, third-person POV",
        "action": "girl and guy dance, guy hold girl's hand",
        "girl": "looks: standing, dancing\nhead: brown/long hair\nclothes: yellow dress",
        "guy": "looks: standing, dancing\nclothes: white shirt, tie, dark pants\nbody: black/short hair",
    },
    # 雨に唄えば: 雨の街灯にぶら下がる
    "singin_rain.png": {
        "picture": "place: city street, night, heavy rain, street lamp\nvibes: joyful\nview: from front, third-person POV",
        "action": "guy hang on lamppost, guy hold closed umbrella",
        "guy": "looks: standing, smile\nclothes: suit, fedora hat\nbody: short hair",
    },
    # ティファニーで朝食を: 早朝のショーウィンドウ
    "tiffany.png": {
        "picture": "place: city street, jewelry store window, early morning\nvibes: elegant, quiet\nview: from behind, third-person POV",
        "action": "girl look at shop window, girl eat pastry",
        "girl": "looks: standing\nhead: updo hair\nclothes: black dress, pearl necklace, sunglasses, long gloves",
    },
    # 魔女の宅急便: ほうきで海辺の町の空を飛ぶ
    "kiki.png": {
        "picture": "place: sky above seaside town, red roofs\nvibes: adventurous, breezy\nview: from side, third-person POV",
        "action": "girl fly on broom, cat ride broom behind girl",
        "girl": "looks: sitting, holding broom\nhead: brown/short hair\nclothes: dark blue dress, red hair ribbon",
        "cat": "looks: sitting\nbody: black fur, big eyes",
    },
    # わんわん物語: 裏路地で1本のスパゲッティを食べる
    "lady_and_tramp.png": {
        "picture": "place: back alley, restaurant table, night\nvibes: romantic, candlelight\nview: from side, third-person POV",
        "action": "dog A and dog B eat same spaghetti strand",
        "dog A": "looks: lying\nbody: tan fur, long ears",
        "dog B": "looks: lying\nbody: gray/scruffy fur",
    },
    # シャイニング: ホテルの廊下に立つ双子
    "shining.png": {
        "picture": "place: hotel hallway, patterned carpet\nvibes: eerie, symmetrical\nview: from front, third-person POV",
        "action": "girl A and girl B stand side by side",
        "girl A": "looks: standing, staring\nhead: brown/short hair\nclothes: light blue dress, white socks",
        "girl B": "looks: standing, staring\nhead: brown/short hair\nclothes: light blue dress, white socks",
    },
    # E.T.: 満月を横切る自転車
    "et_moon.png": {
        "picture": "place: night sky, full moon, forest below\nvibes: magical\nview: from side, third-person POV\nextra: silhouette",
        "action": "boy ride bicycle across moon, alien sit in basket",
        "boy": "looks: sitting\nclothes: red hoodie\nbody: short hair",
        "alien": "looks: sitting\nbody: wrinkled brown skin, long neck",
    },
    # となりのトトロ: 雨の夜のバス停
    "totoro.png": {
        "picture": "place: rural bus stop, night, rain\nvibes: quiet, mysterious\nview: from front, third-person POV",
        "action": "girl hold umbrella, creature stand next to girl",
        "girl": "looks: standing\nhead: short hair\nclothes: skirt, rain boots",
        "creature": "looks: standing\nbody: gray fur, round belly, big ears",
    },
}


def subject_counts(names):
    """場面の人物の段落の数（名前ごとに、場面の中で一番多い数）"""
    counts = Counter()
    for name in names:
        counts |= Counter(base_name(s) for s in SCENES[name] if s not in FIXED)
    return counts


def column_of(section, sections):
    """場面の段落名 → 表の段落名（表で A, B が付いていれば A の方）"""
    return section if section in sections else f"{section} A"


def load_scenes(api, image_dir, names):
    """names の場面の画像を作って読み込み、人物の段落を足して入力する。{画像名: 行の index} を返す"""
    make_images(image_dir, {name: (64, 64) for name in names})
    api.load(image_dir)
    for base, count in subject_counts(names).items():
        have = sum(1 for s in api.table()["sections"] if base_name(s) == base)
        for _ in range(count - have):
            api.add_section(base)
    sections = api.table()["sections"]
    rows = {name: api.row_index(name) for name in names}
    for name in names:
        for section, text in SCENES[name].items():
            api.write(rows[name], text, section=column_of(section, sections))
    return rows
