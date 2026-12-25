"""kind（画面での呼び名。中の名前は groups）: 同じキーの語句をまとめる2階のタグ（例: looks の standing / sitting / lying）

kind は {key, phrases}。名前（name）を付けられ、前後の決まり（affix: suffix / prefix）があれば、名前で終わる / 始まる同じキーの語句も
いつも仲間にする（「 face」の suffix なら crying face も）。排他制限（exclusive。書いていなければ真）の kind は、1枚の画像の1段落に
仲間を1つだけ置ける（候補に出さない・一括入力で足さない・⚠）。1つの語句が入る kind は、キーごとに1つまで。語句の一覧に入れた kind が
先で、どの一覧にも無ければ前後の決まりに合う最初の kind（ほかの kind の一覧に入れた語句は、前後の決まりに合っても仲間にしない）。
一覧に同じ語句を入れた kind は1つにまとめる
"""
from functools import reduce

from caption_format import phrases_of

AFFIXES = ('prefix', 'suffix')
OLD_AFFIXES = {'postfix': 'suffix'}  # 0.5.36 までの共用辞書の名前（読むときに直し、次に共用辞書を保存すると新しい名前で書く）


def naming(group):
    """kind の名前と前後の決まり（名前が文字列でない・空白だけなら無し。決まりは prefix / suffix のときだけ。前の postfix は suffix）"""
    name = group.get('name')
    if not isinstance(name, str) or not name.strip():
        return {}
    affix = group.get('affix')
    affix = OLD_AFFIXES.get(affix, affix) if isinstance(affix, str) else affix
    return {'name': name, **({'affix': affix} if affix in AFFIXES else {})}


def is_exclusive(group):
    """排他制限の kind か（書いていなければ真。偽と書いたときだけ、分類だけの kind）"""
    return group.get('exclusive') is not False


def traits(group):
    """kind の名前・前後の決まりと、排他制限でないこと（排他制限は偽のときだけ書く）"""
    return {**naming(group), **({} if is_exclusive(group) else {'exclusive': False})}


def follows_rule(group, phrase):
    """phrase が kind の前後の決まりに合うか（suffix は名前で終わる、prefix は名前で始まる。名前の空白もそのまま比べる）"""
    named = naming(group)
    affix = named.get('affix')
    return (affix == 'suffix' and phrase.endswith(named['name'])) or (affix == 'prefix' and phrase.startswith(named['name']))


def matches(group, key, phrase):
    """phrase が kind の語句の一覧に入っているか、前後の決まりに合うか（同じキー。ほかの kind の一覧に入れたかは見ない）"""
    return group['key'] == key and (phrase in group['phrases'] or follows_rule(group, phrase))


def in_group(groups, group, key, phrase):
    """phrase が kind の仲間か（入っている kind（group_of）がその kind）"""
    return group_of(groups, key, phrase) is group


def assigned(group, key, phrase):
    """phrase をその kind に付与したか（同じキーで、語句の一覧に入れていて、その kind の前後の決まりに合わない。決まりに合う語句は、
    一覧に入れていても、決まりで入っているのと同じに扱う）"""
    return group['key'] == key and phrase in group['phrases'] and not follows_rule(group, phrase)


def overlaps(a, b):
    """2つの kind が重なるか（同じキーで、同じ語句を一覧に入れている。前後の決まりに合うだけでは重ならない: 一覧が先）"""
    return a['key'] == b['key'] and any(p in a['phrases'] for p in b['phrases'])


def same_label(a, b):
    """2つの kind が同じ印か（同じキーで、名前と前後の決まりが同じ。名前の無い kind はどれとも違う）"""
    return a['key'] == b['key'] and bool(naming(a)) and naming(a) == naming(b)


def label(group):
    """kind の印（.名前・._名前（suffix）・.名前_（prefix）。画面の groupLabel と同じ。名前の無い kind は .K）"""
    named = naming(group)
    name, affix = named.get('name', 'K'), named.get('affix')
    return f".{'_' + name if affix == 'suffix' else name + '_' if affix == 'prefix' else name}"


def drop_orphan_groups(groups, phrases):
    """仲間の語句が1つも無い kind を除く（一覧の語句も、前後の決まりに合う語句も、phrases（(キー, 語句) の集まり）に無いもの。
    決まりに合う語句がほかの kind の一覧に入っていても残す: 決まりは、あとで増えた語句のために残す）"""
    return [g for g in groups if any(matches(g, key, phrase) for key, phrase in phrases)]


def normalize_groups(groups):
    """重なる kind（一覧に同じ語句を入れた kind）と、同じキーで同じ印の kind を1つにまとめ（先に出た kind の位置へ。名前は先に
    あった方、排他制限は一番先の kind）、語句も前後の決まりも無い kind を除く"""
    def merge(merged, group):
        new = {'key': group['key'], 'phrases': list(dict.fromkeys(group['phrases'])), **traits(group)}
        hits = [i for i, g in enumerate(merged) if overlaps(g, new) or same_label(g, new)]
        if not hits:
            return [*merged, new]
        named = next((merged[i] for i in hits if naming(merged[i])), new)
        joined = {'key': group['key'], 'phrases': list(dict.fromkeys([p for i in hits for p in merged[i]['phrases']] + new['phrases'])),
                  **naming(named), **({} if is_exclusive(merged[hits[0]]) else {'exclusive': False})}
        return [joined if i == hits[0] else g for i, g in enumerate(merged) if i == hits[0] or i not in hits]

    return [g for g in reduce(merge, groups, []) if g['phrases'] or 'affix' in g]


def clean_groups(groups):
    """読み込んだ kind のうち形の正しいものだけを残してまとめ直す（手で書き換えたファイルでも落ちないように）"""
    valid = [{'key': g['key'], 'phrases': [p for p in g['phrases'] if isinstance(p, str) and p], **traits(g)}
             for g in groups
             if isinstance(g, dict) and isinstance(g.get('key'), str) and g['key'] and isinstance(g.get('phrases'), list)]
    return normalize_groups(valid)


def group_of(groups, key, phrase):
    """phrase の入っている kind（無ければ None）。語句の一覧に入れた kind が先で、どの一覧にも無ければ前後の決まりに合う最初の kind
    （ほかの kind の一覧に入れた語句は、前後の決まりに合っても仲間にしない）"""
    listed = next((g for g in groups if g['key'] == key and phrase in g['phrases']), None)
    return listed if listed is not None else next((g for g in groups if g['key'] == key and follows_rule(g, phrase)), None)


def blocked_by(groups, text, key, phrase):
    """入力の key の行に、phrase と同じ排他制限の kind の別の語句があればそれを返す（無ければ None）"""
    group = group_of(groups, key, phrase)
    if group is None or not is_exclusive(group):
        return None
    return next((p for k, p in phrases_of(text) if k == key and p != phrase and in_group(groups, group, key, p)), None)
