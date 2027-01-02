// pictag 画面制御
// 表は 画像 × 段落（大kind）の入力欄。入力欄では辞書（使用中の語句）から fzf のように語句を引き出す
'use strict';

const $ = id => document.getElementById(id);

const state = {
    loaded: false,
    projectName: '',
    sections: [],
    rows: [],
    byIndex: new Map(),
    tokenLimit: 507,
    templates: {},        // 確定タグ {picture: [...], subject: [...]}
    fixedSections: [],    // 固定の段落（外せない・改名できない）
    autoKeys: [],         // 自動で作るキー（characters。入力欄には出さない）
    othersSection: '',    // 人物でない物の段落の名前（else。確定タグを持たない）
    candidateGroups: [],  // 語句の候補をまとめる名前の組（女性・男性。ほかの段落は種類ごと）
    foldedSections: new Set(),  // 畳んだ段落の列（プロジェクトごとにブラウザに覚える）
    sideView: '',         // 右端の列に出すもの（hint_by_qwen / preview / preview_lst。出せないものなら先頭。プロジェクトごとにブラウザに覚える）
    sideFolded: true,     // 右端の列を「hint ▶」の幅に畳んでいるか（見ることが少ないので最初は畳む。
                          // プロジェクトごとにブラウザに覚える）
    thumbZoomed: false,   // サムネイルを 1.5 倍に広げているか（プロジェクトごとにブラウザに覚える）
    qwen: false,          // qwen版かmuse版で起動したか（下書きのボタン（🔄🎲📝🪙）とhint_by_qwen・preview_lstを出す）
    drafter: 'comfyui',   // 下書きを頼む先（comfyui / muse。--qwenならcomfyui、--museならmuse。知らせの名前と、答えの列の名前を変える）
    draftSamples: 0,       // 下書きのために選ぶ行の数（サーバーの draft.py の SAMPLE_COUNT。表を読んだときに入れる）
    draftExamples: 0,      // 選んだ行のうち、見本にする行の数（draft.py の EXAMPLE_COUNT。残りの行からは、よく使う語句を渡す）
    draftPublic: 0,        // 見本が足りないときに補う、公開の例の数（サーバーの public_samples.SCENES）
    draftSparseLines: 0,   // actionの行（空行を除く）がこの数以下の行は見本にしない（draft.pyのSPARSE_ACTION_LINES）
    draftBusy: new Map(),  // 下書きを頼んでいる行のindex → 押したボタン（mark_overwrite / random_overwrite / mark_draft / random_draft）
    draftRun: null,        // 選んだ行に1行ずつ頼んでいる間の {mode, cur, all, stop}（💯の右の🔄🎲📝🪙。終わればnull）
    draftLastRun: null,    // 最後に終わったdraftRun（ボタンの下に(終了：今/全部)で、次に押すまで残す）
    thumbBase: null,      // 広げる前のサムネイルの大きさ（px。picture の欄の高さから測る）
    markChoices: {one: [], many: [], auto: []},  // マークの記号（番号の順。排他A〜L、複数★●▲■◆♥♣♠◇♡♧♤、単語①〜㉔）。行のマークは番号で持つ
    autoMarks: [],                     // 単語のマークの設定（番号ごとに {section, key, phrase} か null。プロジェクトごと）
    filter: {one: new Set(), many: new Set(), auto: new Set()},  // 絞り込みで押している印のボタン（番号）
    without: {one: new Set(), many: new Set(), auto: new Set()},  // 押している ☓（番号か、左端の ☓ の 'none'）
    viewChoices: {camera: [], pov: []},  // view のボタン（🎥 の組、👀 の人物ごとの POV）
    phrases: [],          // 辞書の語句 [{section, key, phrase, count, shared}]
    words: [],            // キーなしの文の単語 [{section, word, count, shared}]
    sentences: [],        // キーの無い行の文 [{section, sentence, count, here}]（カンマで分けない。action の文の候補）
    groups: [],           // kind [{key, phrases, name, affix, exclusive}]（共用辞書。中の名前は groups）
    defaultSections: [],  // 新規プロジェクトの段落（共用辞書の画面で語句を足す段落の候補）
    view: 'images',       // 表示中の画面（images / dictionary）
    selected: new Set(),  // 行の index
    allSelected: false,   // 全選択を押してから行の選び方を変えていない（語句の操作の移す・置換は全体に、追加・削除は全行に効く）
    anchor: null,         // Shift 範囲選択の起点（最後にクリックした行）
    dirty: false,
    editor: null,         // 打っている入力欄 {index, section, td, keys, fields, root}（fields: 欄の textarea。data-key がキー、「その他」は空）
    peek: null,           // マウスを乗せて開いた入力欄（形はeditorと同じ。フォーカスが入るとeditorになる）
    suggest: null,        // {el, section, ctx, items, active, moved}
    pending: new Set(),   // 送信中の入力（保存の前に待つ）
    verbChanges: [],      // ⇄ の窓に出した、動詞の形をそろえる案（/verb_forms の changes）
    imageIndex: null,     // 大きい画像の窓で見ている行のindex（閉じているときはnull）
};

// ---- 通信 ----

async function getJson(url) {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`${url}: ${res.status}`);
    return res.json();
}

async function postJson(url, payload) {
    const res = await fetch(url, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(payload || {}),
    });
    if (!res.ok) throw new Error(`${url}: ${res.status}`);
    return res.json();
}

function track(promise) {
    state.pending.add(promise);
    promise.finally(() => state.pending.delete(promise));
    return promise;
}

const settled = () => Promise.allSettled([...state.pending]);

// 例外は画面に出す
const guarded = fn => (...args) => fn(...args).catch(e => setStatus(String(e.message || e), 'error'));

// ---- 表示の小物 ----

function escapeHtml(text) {
    return String(text).replace(/[&<>"']/g, ch => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]));
}

// 時:分:秒（2桁ずつ）
const clock = (d = new Date()) => [d.getHours(), d.getMinutes(), d.getSeconds()].map(n => String(n).padStart(2, '0')).join(':');

// メッセージは出た時刻と並べる（出たままでも、いつのメッセージか分かる）
function setStatus(message, kind = '') {
    $('statusTime').textContent = message ? clock() : '';
    $('status').textContent = message;
    $('status').className = kind;
}

function setDirty(dirty) {
    state.dirty = dirty;
    $('saveButton').textContent = dirty ? '保存 *' : '保存';
    $('saveButton').disabled = !state.loaded;
    $('renameProjectButton').disabled = !state.loaded;
}

// 欄の高さを中身に合わせる（枠の分を足す。まとめて測り、表の組み直しを1回にする）
function autosizeAll(els) {
    els.forEach(el => { el.style.height = 'auto'; });
    const heights = els.map(el => {
        const style = getComputedStyle(el);
        return el.scrollHeight + parseFloat(style.borderTopWidth) + parseFloat(style.borderBottomWidth);
    });
    els.forEach((el, i) => { el.style.height = `${heights[i]}px`; });
}

const autosize = el => autosizeAll([el]);

// ---- 入力の解釈（caption_format.py / words.py と同じ規則） ----

function splitPhrases(text) {
    return [...new Set(text.split(',').map(p => p.trim()).filter(Boolean))];
}

function parseLine(line) {
    const body = line.trim().replace(/^-+/, '').trim();
    const colon = body.indexOf(':');
    const key = colon >= 0 ? body.slice(0, colon).trim() : '';
    if (colon >= 0 && key && !key.includes(',')) return {key, phrases: splitPhrases(body.slice(colon + 1))};
    return {key: '', phrases: splitPhrases(body)};
}

const renderInputLine = (key, phrases) => (key ? `${key}: ${phrases.join(', ')}` : phrases.join(', '));

function addPhrase(text, key, phrase) {
    const trimmed = text.replace(/\s+$/, '');
    const lines = trimmed ? trimmed.split('\n') : [];
    const parsed = lines.map(parseLine);
    if (parsed.some(p => p.key === key && p.phrases.includes(phrase))) return text;
    const at = key ? parsed.findIndex(p => p.key === key) : -1;
    if (at < 0) return [...lines, renderInputLine(key, [phrase])].join('\n');
    return [...lines.slice(0, at), renderInputLine(key, [...parsed[at].phrases, phrase]), ...lines.slice(at + 1)].join('\n');
}

// 1行を整える: 行頭で重なった同じキー（"looks: looks :"）は1つにまとめる。続いたカンマ（",, " ", ," ",  ,"）は1つにして、
// カンマの後ろは空白1つ（"a,b" "a,  b" "a , b" → "a, b"）。語の間に続いた空白は1つ。値の頭と行末のカンマ・空白（候補の確定で付く ", "）は落とす。
// 「.」の前の空白は消し（"sits ." → "sits."。".5" のような数は残す）、続いた「.」は1つ（".." "..." → "."）
const tidyLine = line => line
    .replace(/^(\s*-*\s*)([^\s,:][^,:]*?)\s*:(?:\s*\2\s*:)+/, '$1$2:')
    .replace(/\s*,[\s,]*/g, ', ')
    .replace(/(?<=\S)\s{2,}(?=\S)/g, ' ')
    .replace(/^(\s*-*\s*[^,:]*:)?\s*,\s*/, (match, head) => (head ? `${head} ` : ''))
    .replace(/(?<=\S)\s+\.(?!\d)/g, '.')
    .replace(/\.{2,}/g, '.')
    .replace(/[\s,]+$/, '');

// action のキーの無い文を「.」で終える: 「, .」は「.」、行末のカンマも「.」（「.」の後ろのカンマは、整えるときに落とすだけ）
const endSentence = line => line
    .replace(/(?<=\S)\s*,[\s,]*\./g, '.')
    .replace(/(?<=[^\s,.])\s*,[\s,]*$/, '.');

// キーのある行では、語の後に続けた2つ以上のスペースは、カンマと同じ語句の区切り（"smile  big eyes" → "smile, big eyes"）
const spacesToCommas = text => text.replace(/(?<=[^\s,:]) {2,}(?=[^\s,])/g, ', ');

// 1行: キーのある行だけ、キーの後ろを直す（キーの無い文は、整えるときに空白1つにまとめる）
function spacesToCommasInLine(line) {
    if (!parseLine(line).key) return line;
    const colon = line.indexOf(':');
    return line.slice(0, colon + 1) + spacesToCommas(line.slice(colon + 1));
}

// 入力欄の値（{key, value}）: キーの欄は全部、「その他」の欄と1つだけの欄はキーのある行だけ
const spacesToCommasInField = f => ({...f, value: f.key ? spacesToCommas(f.value) : f.value.split('\n').map(spacesToCommasInLine).join('\n')});

// 「その他」の欄で、値の無いキーの行（mirror:）の次からのキーの無い行を、空行か次のキーの行まで、そのキーの行に空白でつなぐ
// （else の物ごとの文: mirror: face reflects on mirror. ball reflects on mirror.）
function foldBareKeys(lines) {
    const out = [];
    let open = false;  // 直前が、値の無いキーの行か、その続き
    for (const line of lines) {
        const {key, phrases} = parseLine(line);
        if (open && !key && phrases.length) {
            out[out.length - 1] = `${out[out.length - 1].trimEnd()} ${line.trim().replace(/^-+/, '').trim()}`;
            continue;
        }
        open = Boolean(key) && !phrases.length;
        out.push(line);
    }
    return out;
}

// 「.」はタグの頭に置かない（「.」で始まるのは kind の名前）: キーのある行は、文字と文字の間の「.」（cute.smile）をカンマにし、
// 語句の頭の「.」を外す（1.5 のような数の「.」は残す）。キーの無い文は、文字と文字の間の「.」（smiles.girl）で行を分ける
function fixDots(line) {
    if (!parseLine(line).key) return line.replace(/(?<=\p{L})\.(?=\p{L})/gu, '.\n');
    const colon = line.indexOf(':');
    return line.slice(0, colon + 1) + line.slice(colon + 1)
        .replace(/(?<=\p{L})\.(?=\p{L})/gu, ', ')
        .replace(/(^|,)\s*\.+(?=\S)/g, '$1 ');
}

// 行頭の空白とmdの箇条書きの「- 」を外す（parseLineと同じく、「-」の後ろに空白が無くても外す。draft.pyのdrop_bulletと同じ）
const dropBullet = line => line.replace(/^\s*-*\s*/, '');

// actionの各行の、行頭の空白とmdの箇条書きの「- 」を外してから（キーのある行も。1行に続けた文の頭も）、キーの無い文を1文ずつに
// 分け（. ! ?と空白の後ろ）、. ! ?で終わらない文に「.」を足し、昇順（大文字・小文字は問わない）に並べる。キーのある行は、
// 書いた順のまま前に置く（draft.pyのtidy_sentencesと同じ）
function orderSentences(lines) {
    const lower = s => s.toLowerCase();
    const sentences = lines.filter(line => !parseLine(line).key)
        .flatMap(line => line.split(/(?<=[.!?])\s+/))
        .map(dropBullet)
        .filter(s => /[^\s,.!?]/.test(s))
        .map(s => (/[.!?]$/.test(s) ? s : `${s}.`));
    sentences.sort((a, b) => (lower(a) < lower(b) ? -1 : lower(a) > lower(b) ? 1 : 0));
    return [...lines.filter(line => parseLine(line).key).map(dropBullet), ...sentences];
}

// 保存する形に整える: 「.」を直し、各行を整え、空行と値の無いキーの行を落とす。actionの文は並べ直す（orderSentences）
function tidyInput(text, section) {
    const sentence = line => section === 'action' && !parseLine(line).key;
    const lines = text.split('\n')
        .flatMap(line => fixDots(line).split('\n'))
        .map(line => tidyLine(sentence(line) ? endSentence(line) : line))
        .filter(line => parseLine(line).phrases.length > 0);
    return (section === 'action' ? orderSentences(lines) : lines).join('\n');
}

const baseName = section => section.replace(/ [A-Z]$/, '');  // guy A → guy（subjects.py の base_name と同じ）

// 段落の確定タグ（キーの並び）: 自分の名前の組、無ければ A, B を除いた名前の組（girl B → girl。subjects.py の template_keys と同じ）。
// どちらも無ければ、固定の段落と else（人物でない物の段落）は無し、ほかの人物などの段落は subject
function templateKeys(section) {
    const own = [section, baseName(section)].find(name => Object.hasOwn(state.templates, name));
    if (own) return state.templates[own];
    const none = state.fixedSections.includes(section) || baseName(section) === state.othersSection;
    return none ? [] : (state.templates.subject || []);
}

// 入力欄に出すキー（自動で作るキーは除く）
const editKeys = section => templateKeys(section).filter(key => !state.autoKeys.includes(key));

// 行のうち、key の行の語句
function phrasesOfKey(text, key) {
    return (text || '').split('\n').map(parseLine).filter(p => p.key === key).flatMap(p => p.phrases);
}

// 確定タグのキーを並びどおりに置いた行（値の無いキーは「key: 」）。ほかの行はその後ろ
function mergeTemplate(text, keys) {
    const lines = text ? text.split('\n') : [];
    const parsed = lines.map(parseLine);
    const used = new Set();
    const keyLines = keys.map(key => {
        const at = parsed.findIndex((p, i) => p.key === key && !used.has(i));
        if (at < 0) return `${key}: `;
        used.add(at);
        return lines[at];
    });
    return [...keyLines, ...lines.filter((line, i) => !used.has(i) && line.trim())];
}

// 入力欄に分ける: 確定タグのキーごとの欄にそのキーの値（同じキーの行はまとめる）。ほかの行（キーの無い文・確定タグに無いキー）は「その他」の欄
function splitText(text, keys) {
    const lines = (text || '').split('\n').filter(line => line.trim());
    const values = Object.fromEntries(keys.map(key => [key, [...new Set(phrasesOfKey(text, key))].join(', ')]));
    return {values, rest: lines.filter(line => !keys.includes(parseLine(line).key))};
}

// 入力欄から入力に戻す（fields: [{key, value}]。「その他」の欄はキーが空）。確定タグのキーは並びどおりに1行ずつで、キーの欄の改行も語句の区切り。
// 「その他」の欄に書いた同じキーの行もまとめる（同じ語句は1つ）。ほかの行はその後ろ
function composeEditor(fields, keys) {
    const rest = foldBareKeys(fields.filter(f => !f.key).flatMap(f => f.value.split('\n')));
    const keyLines = keys.map(key => `${key}: ${splitPhrases([
        ...fields.filter(f => f.key === key).map(f => f.value.replace(/\n/g, ',')),
        ...rest.filter(line => parseLine(line).key === key).map(line => line.slice(line.indexOf(':') + 1)),
    ].join(',')).join(', ')}`);
    return [...keyLines, ...rest.filter(line => !keys.includes(parseLine(line).key))].join('\n');
}

// キーの欄の後ろに語句を足す（もう入っていれば足さない）
function appendPhrase(value, phrase) {
    if (splitPhrases(value.replace(/\n/g, ',')).includes(phrase)) return value;
    const kept = value.replace(/[\s,]+$/, '');
    return kept ? `${kept}, ${phrase}` : phrase;
}

// 入力の キー → 語句（キーのある行だけ）
function phrasesByKey(text) {
    const byKey = {};
    for (const {key, phrases} of (text || '').split('\n').map(parseLine)) {
        if (key) byKey[key] = [...(byKey[key] || []), ...phrases];
    }
    return byKey;
}

// ---- kind（groups.py と同じ規則。排他制限の kind は、1枚の画像の1段落に仲間を1つだけ） ----

// 名前があるか（空白だけは無し）。前後の決まりは名前があるときだけ
const named = g => typeof g.name === 'string' && g.name.trim() !== '';

// 排他制限の kind か（書いていなければ排他制限あり）
const exclusiveKind = g => g.exclusive !== false;

// 前後の決まりに合うか（suffix は名前で終わる、prefix は名前で始まる。名前の空白もそのまま比べる）
const followsRule = (g, phrase) => named(g) && (g.affix === 'suffix' ? phrase.endsWith(g.name) : g.affix === 'prefix' && phrase.startsWith(g.name));

// 語句の入っている kind（同じキー）: 語句の一覧に入れた kind が先で、どの一覧にも無ければ前後の決まりに合う最初の kind
// （ほかの kind の一覧に入れた語句は、前後の決まりに合っても仲間にしない。サーバーの group_of と同じ）
const groupOf = (key, phrase) => state.groups.find(g => g.key === key && g.phrases.includes(phrase))
    || state.groups.find(g => g.key === key && followsRule(g, phrase));

// kind の仲間か（語句の入っている kind が、その kind）
const inGroup = (g, key, phrase) => groupOf(key, phrase) === g;

// 同じ排他制限の kind の別の語句が、もう入っているか（入っていれば候補に出さない）
function blockedIn(byKey, key, phrase) {
    const group = groupOf(key, phrase);
    return Boolean(group) && exclusiveKind(group) && (byKey[key] || []).some(p => p !== phrase && inGroup(group, key, p));
}

// 語句のうち2つ以上が仲間の排他制限の kind（ぶつかっている）
const conflictOf = (key, phrases) => state.groups.find(g => exclusiveKind(g) && phrases.filter(p => inGroup(g, key, p)).length >= 2);

// kind の印（kind はいつも「.」で始まる）: suffix は ._名前、prefix は .名前_、決まりなしは .名前。名前が無ければ .K1, .K2 …（i は並びの位置）
const groupLabel = (g, i) => `.${!named(g) ? `K${i + 1}` : g.affix === 'suffix' ? `_${g.name}` : g.affix === 'prefix' ? `${g.name}_` : g.name}`;

// kind の説明（印と ⚠ の title）: 印、前後の決まりと排他制限、一覧の語句
function groupTitle(g, i) {
    const rule = !named(g) ? '' : g.affix === 'suffix' ? `「${g.name}」で終わる語句も` : g.affix === 'prefix' ? `「${g.name}」で始まる語句も` : '';
    const notes = [rule, exclusiveKind(g) ? '排他制限' : ''].filter(Boolean).join('。');
    return `kind ${groupLabel(g, i)}${notes ? `（${notes}）` : ''}: ${g.phrases.join(' / ')}`;
}

// ---- あいまい検索（打った文字が順に含まれる語句を拾う。連続・語頭の一致を高く） ----

function fuzzyScore(query, text) {
    const q = query.toLowerCase().replace(/\s+/g, '');
    const t = text.toLowerCase();
    if (!q) return 0;
    let score = t.startsWith(query.toLowerCase()) ? 10 : 0;
    let from = 0;
    let prev = -2;
    for (const ch of q) {
        const at = t.indexOf(ch, from);
        if (at < 0) return null;
        const wordStart = at === 0 || /[\s\-_/:,]/.test(t[at - 1]);
        score += 1 + (at === prev + 1 ? 4 : 0) + (wordStart ? 3 : 0);
        prev = at;
        from = at + 1;
    }
    return score - t.length * 0.02;
}

// 語の後ろ（カーソルの前）に続くスペースの数
const spacesAfterWord = before => (before.match(/\S( *)$/) || ['', ''])[1].length;

// キーなしの文で、語の後にスペースを2つ続けた（打たなくても単語の候補を出す合図。3つ目でしまう）
const calledBySpaces = ctx => !ctx.query && ctx.spaces === 2;

// キーなしの文の途中で、文の候補を探す文字: 行頭（at）から打った所までの text（空白とカンマは区切りの空白1つに。girl, i → girl i）。
// typed は打ったままの文字（action の文の続きを探す）
const sentenceQuery = (text, at) => ({sentence: text.replace(/[\s,]+/g, ' '), sentenceStart: at, typed: text});

// キーのある行で打っている語句: raw はカンマ（キーのコロン・欄の改行）の後ろからカーソルまで、at は raw の頭の位置
// 語の後に2つ以上続けたスペースはカンマと同じで、その後ろが打っている語句（何も打っていなければ、カンマの後ろと同じ候補を出す。
// 3つ目でもしまわない）。選んだ語句は、そのスペースから置き換える
function phraseQuery(raw, at) {
    const spaced = raw.match(/^(.*[^\s,:])( {2,})(.*)$/);
    if (spaced) return {query: spaced[3], queryStart: at + spaced[1].length};
    const query = raw.trimStart();
    return {query, queryStart: at + raw.length - query.length};
}

// 選んだ単語の後ろに付ける区切り: 行末なら ", "（欄を離れると行末のカンマは消える）。後ろに語が続けば空白、空白かカンマが続けば付けない
const wordSeparator = after => (!after.trim() ? ', ' : /^[\s,]/.test(after) ? '' : ' ');
// キーのある行の語句の前後: カンマ（キーのコロン）のすぐ後ろに入れるときは前に空白、語のすぐ後ろ（スペース2つで出した候補）なら ", "。
// 後ろに語が続けばカンマで区切り、行末は ", "
const phraseBefore = (value, at) => (/[,:]/.test(value[at - 1] || '') ? ' ' : /\S/.test(value[at - 1] || '') ? ', ' : '');
const phraseAfter = after => (!after.trim() ? ', ' : /^\s*,/.test(after) ? '' : /^\s/.test(after) ? ',' : ', ');

// 入力欄のカーソル位置の文脈
// mode: phrase = キーのある行の語句 / word = キーなしの文の途中の単語（spaces は語の後ろに続くスペースの数。sentence は文の候補を探す文字）/
// start = 行頭（キー・語句・文・単語）。word と start の typed は、行頭（sentenceStart）から打ったままの文字（action の文の続きを探す）
// 範囲を選んでいるときは、選んだ文字を候補で置き換えるので、無いものとして見る（end は置き換える範囲の終わり）
function contextOf(el) {
    const caret = el.selectionStart;
    const end = el.selectionEnd;
    const value = el.value.slice(0, caret) + el.value.slice(end);
    const lineStart = value.lastIndexOf('\n', caret - 1) + 1;
    const lineEndAt = value.indexOf('\n', caret);
    const lineEnd = lineEndAt < 0 ? value.length : lineEndAt;
    const before = value.slice(lineStart, caret);
    const after = value.slice(caret, lineEnd);
    const base = {end, after, current: parseLine(spacesToCommasInLine(value.slice(lineStart, lineEnd))).phrases,
        cellPhrases: phrasesByKey(value)};
    const colon = before.indexOf(':');
    const keyPart = colon >= 0 ? before.slice(0, colon).replace(/^\s*-*\s*/, '').trim() : '';
    if (colon >= 0 && keyPart !== '' && !keyPart.includes(',')) {
        const segment = Math.max(before.lastIndexOf(','), colon) + 1;
        return {...base, mode: 'phrase', key: keyPart, ...phraseQuery(before.slice(segment), lineStart + segment)};
    }
    const prefix = before.match(/^\s*-*\s*/)[0].length;
    const rest = before.slice(prefix);
    const lastBreak = Math.max(rest.lastIndexOf(' '), rest.lastIndexOf(','), rest.lastIndexOf('\t'));
    if (lastBreak >= 0) {
        return {...base, mode: 'word', key: null, query: rest.slice(lastBreak + 1), queryStart: lineStart + prefix + lastBreak + 1,
            spaces: spacesAfterWord(rest), ...sentenceQuery(rest, lineStart + prefix)};
    }
    return {...base, mode: 'start', key: null, query: rest, queryStart: lineStart + prefix, typed: rest, sentenceStart: lineStart + prefix};
}

// 選んだ範囲をクリックで外したときの文脈: カーソルが語の終わり（後ろが空白・カンマ・行末など）なら、前の語を打ちかけと見ず、
// 全部の候補を出してカーソルの位置に足す（ABC| で XXX を選ぶと ABC, XXX）。語の途中と、キーの無い文はふだんどおり
const appendAtCaret = contextFor => el => {
    const ctx = contextFor(el);
    return ctx.mode === 'phrase' && !/^[^\s,:.]/.test(ctx.after) ? {...ctx, query: '', queryStart: el.selectionStart} : ctx;
};

// 開いた入力欄の文脈: キーの欄はいつもそのキーの語句（カンマと改行で区切る）。「その他」の欄と1つだけの欄は contextOf と同じ
// その欄にもう入っている語句（cellPhrases）は全部の欄から見る。打っている欄の選んだ範囲は、無いものとして見る
function editorContext(el) {
    const caret = el.selectionStart;
    const end = el.selectionEnd;
    const value = el.value.slice(0, caret) + el.value.slice(end);
    const fields = state.editor.fields.map(f => spacesToCommasInField({key: f.dataset.key, value: f === el ? value : f.value}));
    const cellPhrases = phrasesByKey(composeEditor(fields, state.editor.keys));
    if (!el.dataset.key) return {...contextOf(el), cellPhrases};
    const before = value.slice(0, caret);
    const lineEndAt = value.indexOf('\n', caret);
    const segment = Math.max(before.lastIndexOf(','), before.lastIndexOf('\n')) + 1;
    return {end, after: value.slice(caret, lineEndAt < 0 ? value.length : lineEndAt), current: splitPhrases(spacesToCommas(value).replace(/\n/g, ',')),
        cellPhrases, mode: 'phrase', key: el.dataset.key, ...phraseQuery(before.slice(segment), segment)};
}

function keepBest(items) {
    const best = new Map();
    for (const item of items) {
        const prev = best.get(item.label);
        if (!prev || prev.bonus < item.bonus) best.set(item.label, item);
    }
    return [...best.values()];
}

const wordBonus = (w, section) => (w.section === section ? 3 : 0) + Math.log1p(w.count);

// 語句の候補の種類: 女性（girl・woman）・男性（guy・man・boy）はそれぞれ組でまとめ、ほかは A, B を除いた名前
function kindOf(section) {
    const base = baseName(section);
    return (state.candidateGroups.find(group => group.includes(base)) || [base])[0];
}

const sameKind = (a, b) => kindOf(a) === kindOf(b);

// 打っている語句: カーソルの前の打ちかけと、後ろに続く同じ語句の残り（次のカンマ・改行まで。打ちかけが無ければ無し）
const typedPhrase = ctx => (ctx.query ? ctx.query + ctx.after.split(/[,\n]/)[0] : '').trim();
// もう入っている語句（同じ語句を2つ書かないよう、候補に出さない）。打っている語句そのものは数えない（最後まで打った語句も、途中を直して
// いる語句も出す。数えると、smilingと打ち終えたところでsmilingが候補から消え、Enterでほかの語句に変わる）
const alreadyIn = (ctx, phrase) => ctx.current.includes(phrase) && phrase !== typedPhrase(ctx);

// キーのある行: 同じ種類の段落でそのキーに使われた語句（打っていなくても使用回数の多い順に出す）。もう入っている語句と、同じ排他制限の
// kindの語句が入っていれば出さない
function phraseCandidates(section, ctx) {
    return keepBest(state.phrases
        .filter(p => p.key === ctx.key && sameKind(p.section, section) && !alreadyIn(ctx, p.phrase)
            && !blockedIn(ctx.cellPhrases, p.key, p.phrase))
        .map(p => ({kind: 'phrase', label: p.phrase, match: p.phrase, phrase: p.phrase, count: p.count, here: p.here, bonus: wordBonus(p, section)})));
}

// キーなしの文の単語（1文字以上打ったとき。語の後にスペースを2つ続けたときは、打たなくても使用回数の多い順に出す）
function wordCandidates(section, ctx) {
    if (!(ctx.query || calledBySpaces(ctx))) return [];
    return keepBest(state.words.map(w => ({kind: 'word', label: w.word, match: w.word, word: w.word, count: w.count, here: w.here, bonus: wordBonus(w, section)})));
}

// ---- action の文の候補: 使っている文（どの段落のキーの無い行も。カンマで分けず、. ! ? で1文ずつ。ピリオドの有り無しだけ違う文は1つ） ----

// 文を比べる形（大文字・小文字と、空白の数・カンマの前後の空白は問わない）
const sentenceKey = text => text.toLowerCase().replace(/\s*,\s*/g, ', ').replace(/\s+/g, ' ').trim();
// 文末の . ! ? を外す
const withoutEnd = sentence => sentence.replace(/[.!?]$/, '');

// 文の続きの索引（辞書を読み直したときだけ作り直す）: continuations は、文のカンマの前と文末の . ! ? の前まで（sentenceKey）→
// その続き（rest: 「.」や「, with bicycle.」）と文。stems は、ほかの文がカンマで続く文（候補には文末の . ! ? を外して出す）
function sentenceIndex() {
    if (sentenceIndex.of === state.sentences) return sentenceIndex.index;
    const continuations = new Map();
    for (const s of state.sentences) {
        const cuts = [...s.sentence.matchAll(/,/g)].map(m => m.index);
        if (/[.!?]$/.test(s.sentence)) cuts.push(s.sentence.length - 1);
        for (const cut of cuts) {
            const key = sentenceKey(s.sentence.slice(0, cut));
            if (!key) continue;
            if (!continuations.has(key)) continuations.set(key, []);
            continuations.get(key).push({...s, rest: s.sentence.slice(cut)});
        }
    }
    const extended = s => (continuations.get(sentenceKey(withoutEnd(s.sentence))) || []).some(c => c.rest.startsWith(','));
    sentenceIndex.of = state.sentences;
    sentenceIndex.index = {continuations, stems: new Set(state.sentences.filter(extended).map(s => s.sentence))};
    return sentenceIndex.index;
}

// actionの文の候補（kindはline。選ぶと行の頭から置き換える）。ほかの文がカンマで続く文は、文末の . ! ? を外して出す（選ぶと続きを出す）。
// bare（帯の語句の操作の欄）なら、どの文も文末の「.」を外して出す（「.」は実行するときに足す）
function sentenceItems(section, extra = {}, bare = false) {
    const {stems} = sentenceIndex();
    return state.sentences.map(s => {
        const label = stems.has(s.sentence) ? withoutEnd(s.sentence) : bare ? withoutPeriod(s.sentence) : s.sentence;
        return {kind: 'line', label, match: label, phrase: label, count: s.count, here: s.here, bonus: wordBonus(s, section), ...extra};
    });
}

// 続きを探す、行頭から打った所: 語で終わるか、語の後ろのカンマ（と空白）で終わるとき（カンマと空白は除く）。空白だけで終わる所
// （次の語を打つ所。スペース2つで単語を出す所）と、. ! ? で終わる所（書き終えた文）では探さない
const stemTyped = typed => (/,\s*$/.test(typed) ? typed.replace(/[\s,]+$/, '') : /[^\s,.!?]$/.test(typed) ? typed : '');

// action で、行頭から打った所が使っている文の . ! ? の前かカンマの前と同じなら、その文の続きだけを出す（文末の . ! ? が上、あとは
// 使用回数の多い順）。選ぶと、行の頭から打った所までをその文にする。後ろに語が続く所では出さない。bare（帯の語句の操作の欄）なら、
// 続きの文末の「.」を外し、「.」だけの続きは出さない
function continuationCandidates(section, ctx) {
    if (section !== 'action' || ctx.typed === undefined || ctx.after.trim()) return [];
    const typed = stemTyped(ctx.typed);
    const found = (typed && sentenceIndex().continuations.get(sentenceKey(typed))) || [];
    const ending = item => /^[.!?]$/.test(item.label);
    const bare = s => (ctx.bare ? {...s, rest: withoutPeriod(s.rest), sentence: withoutPeriod(s.sentence)} : s);
    return keepBest(found.map(bare).filter(s => s.rest)
        .map(s => ({kind: 'line', label: s.rest, phrase: s.sentence, count: s.count, here: s.here, bonus: wordBonus(s, section),
            from: ctx.sentenceStart, continuing: true})))
        .sort((a, b) => ending(b) - ending(a) || b.count - a.count || a.label.localeCompare(b.label))
        .slice(0, 20);
}

// キーなしの文の途中の文: 行頭から打った所まで（sentence）であいまい検索する（単語を1文字以上打ったとき。後ろに語が続く所では出さない）。
// 選ぶと、行の頭から打った所までを置き換える。action は使っている文（sentenceItems）
function sentenceCandidates(section, ctx) {
    if (!ctx.query || ctx.after.trim()) return [];
    const extra = {query: ctx.sentence, from: ctx.sentenceStart};
    if (section === 'action') return keepBest(sentenceItems(section, extra, ctx.bare));
    return keepBest(state.phrases.filter(p => !p.key).map(p => ({kind: 'line', label: p.phrase, match: p.phrase, phrase: p.phrase,
        count: p.count, here: p.here, bonus: wordBonus(p, section), ...extra})));
}

// 空白とカンマを潰し、小文字にする（行頭から打った所で始まる文を探す。guy is, looking a → guyislookinga）
const squashed = text => text.toLowerCase().replace(/[\s,]+/g, '');

// キーなしの文の途中: 単語と、行頭から打った所までに合う文（合う度合いの順に混ぜる）。actionは、行頭から打った所で始まる文
// （空白とカンマを潰して比べる。guy is looking a → guy is looking at girl.）が全部の単語より上で、ほかの文は全部の単語より下（rank）
function inSentenceCandidates(section, ctx) {
    const sentences = sentenceCandidates(section, ctx);
    if (section !== 'action') return [...wordCandidates(section, ctx), ...sentences];
    const typed = squashed(ctx.sentence);
    return [...wordCandidates(section, ctx).map(item => ({...item, rank: 1})),
        ...sentences.map(item => ({...item, rank: squashed(item.match).startsWith(typed) ? 0 : 2}))];
}

// 行頭: キー、キー付きの語句（同じ種類の段落のもの。その欄の同じキーにもう入っているものは出さない）、キーなしの文、単語（1文字以上打ったときだけ）。
// action の文は使っている文（sentenceItems）で、全部のキー・語句・単語より上（rank）
function lineStartCandidates(section, ctx) {
    if (!ctx.query) return [];
    const action = section === 'action';
    const later = action ? {rank: 1} : {};
    return keepBest([
        ...state.phrases.flatMap(p => {
            const bonus = wordBonus(p, section);
            if (!p.key) return action ? [] : [{kind: 'line', label: p.phrase, match: p.phrase, phrase: p.phrase, count: p.count, here: p.here, bonus}];
            const inCell = (ctx.cellPhrases[p.key] || []).includes(p.phrase);
            const keyed = inCell || !sameKind(p.section, section) || blockedIn(ctx.cellPhrases, p.key, p.phrase) ? []
                : [{kind: 'keyed', label: `${p.key}: ${p.phrase}`, match: p.phrase, key: p.key, phrase: p.phrase, count: p.count, here: p.here, bonus,
                    ...later}];
            return [{kind: 'key', label: `${p.key}:`, match: p.key, key: p.key, count: 0, bonus: bonus + 1, ...later}, ...keyed];
        }),
        ...(action ? sentenceItems(section) : []),
        ...wordCandidates(section, ctx).map(item => ({...item, ...later})),
    ]);
}

// 語句の操作の追加・削除でキーなしを選んだとき: 文と単語（1文字以上打ったときだけ）。actionの文は使っている文（文末の「.」を外して
// 出す）で、全部の単語より上（rank）
function keylessCandidates(section, ctx) {
    if (!ctx.query) return [];
    if (section === 'action') {
        return keepBest([...sentenceItems(section, {}, ctx.bare), ...wordCandidates(section, ctx).map(item => ({...item, rank: 1}))]);
    }
    return keepBest([
        ...state.phrases.filter(p => !p.key)
            .map(p => ({kind: 'line', label: p.phrase, match: p.phrase, phrase: p.phrase, count: p.count, here: p.here, bonus: wordBonus(p, section)})),
        ...wordCandidates(section, ctx),
    ]);
}

// 語句の操作の移動・置換の語句の欄（actionを除く。actionはwholeSentenceCandidates）: その段落（A, Bも。sectionはA, Bを除いた名前）の
// そのキーで使っている語句。キーなし（単語のマークの文）は、文末の「.」を外して出す。単語のマークのanyは、どの段落・どのキーの語句も出す
function movingCandidates(section, ctx) {
    const any = section === ANY_SECTION;
    return keepBest(state.phrases
        .filter(p => (any || (p.key === ctx.key && baseName(p.section) === section)) && !alreadyIn(ctx, p.phrase))
        .map(p => {
            const phrase = p.key ? p.phrase : withoutPeriod(p.phrase);
            return {kind: 'phrase', label: phrase, match: phrase, phrase, count: p.count, here: p.here, bonus: Math.log1p(p.count)};
        }));
}

// 語句の操作の移動・置換でactionを選んだときの語句の欄: 使っている文（文の全体と、ほかの文がカンマで続く文のカンマの前まで。文末の
// 「.」を外して出す）だけ（カンマの後ろだけの語句と単語は出さない。置換後の語句を打ち終えたEnterで実行できるよう）
function wholeSentenceCandidates(section, ctx) {
    return ctx.query ? keepBest(sentenceItems(section, {}, true)) : [];
}

const CANDIDATE_SOURCES = {phrase: phraseCandidates, word: inSentenceCandidates, start: lineStartCandidates, keyless: keylessCandidates,
    moving: movingCandidates, sentence: wholeSentenceCandidates};

// 打った文字とぴったり同じ候補か（大文字小文字と前後の空白は問わない）
const exactly = (query, item) => query.trim().toLowerCase() === item.match.toLowerCase();

// 打った文字で探す（文の途中の文の候補は、行頭から打った所までで）。rank の小さい組が上（action の行頭は文、文の途中は単語）。
// 同じ組では、打った文字とぴったり同じ候補が上（最後まで打った語句を、件数の多いほかの語句が追い越さない。Enterでほかの語句に変わらない）。
// action の文の続きがあれば、続きだけ（continuationCandidates）
function candidates(section, ctx) {
    const rest = continuationCandidates(section, ctx);
    if (rest.length) return rest;
    return CANDIDATE_SOURCES[ctx.mode](section, ctx)
        .map(item => ({...item, score: fuzzyScore(item.query ?? ctx.query, item.match), exact: exactly(item.query ?? ctx.query, item)}))
        .filter(item => item.score !== null)
        .sort((a, b) => (a.rank ?? 0) - (b.rank ?? 0) || b.exact - a.exact || (b.score + b.bonus) - (a.score + a.bonus))
        .slice(0, 20);
}

function showSuggestions(el, section, contextFor = contextOf) {
    const ctx = contextFor(el);
    const items = candidates(section, ctx);
    if (!items.length) {
        hideSuggestions();
        return;
    }
    state.suggest = {el, section, ctx, items, active: 0, moved: false};
    const list = $('suggestions');
    // 件数は「開いているプロジェクトの件数（ほかのプロジェクトだけの件数）」
    list.innerHTML = items.map((item, i) =>
        `<li role="option" data-i="${i}"${i === 0 ? ' class="active"' : ''}>${escapeHtml(item.label)}` +
        `${item.count ? `<span class="count">${item.here}（${item.count - item.here}）</span>` : ''}</li>`).join('');
    list.hidden = false;
    const rect = el.getBoundingClientRect();
    const below = rect.bottom + list.offsetHeight <= window.innerHeight;
    list.style.left = `${rect.left}px`;
    list.style.top = `${below ? rect.bottom : Math.max(0, rect.top - list.offsetHeight)}px`;
}

function hideSuggestions() {
    state.suggest = null;
    $('suggestions').hidden = true;
}

function moveActive(step) {
    const s = state.suggest;
    s.active = (s.active + step + s.items.length) % s.items.length;
    s.moved = true;
    [...$('suggestions').children].forEach((li, i) => li.classList.toggle('active', i === s.active));
    $('suggestions').children[s.active].scrollIntoView({block: 'nearest'});
}

// 「その他」の欄で選んだ確定タグのキー: 打ちかけの文字を消し、キー付きの語句はそのキーの欄の後ろに足す。キーだけなら、その欄へ移る
function acceptIntoField(el, ctx, field, item) {
    const without = el.value.slice(0, ctx.queryStart) + el.value.slice(ctx.end);
    el.value = without.split('\n').filter(line => line.trim()).join('\n');
    el.setSelectionRange(el.value.length, el.value.length);
    if (item.kind === 'keyed') {
        field.value = appendPhrase(field.value, item.phrase);
        autosize(field);
        paintWhitespace(field);
        el.dispatchEvent(new Event('input'));
        return;
    }
    autosize(el);
    paintWhitespace(el);
    const kept = field.value.replace(/[\s,]+$/, '');
    field.value = kept ? `${kept}, ` : '';
    field.focus();
    field.setSelectionRange(field.value.length, field.value.length);
    field.dispatchEvent(new Event('input'));  // そのキーの語句の候補を出す
}

// カーソルが語の途中（前も後ろも語の文字。floo|r）なら、後ろに続く同じ語の残り（r）も、選んだ候補で置き換える
// （空白・カンマ・コロン・ピリオドの先は残す。語の頭（前が空白やカンマ）では、後ろの語の前に足すので置き換えない）
function withWordTail(ctx) {
    const tail = /[^\s,:.]$/.test(ctx.query) ? ctx.after.match(/^[^\s,:.]*/)[0] : '';
    return {...ctx, end: ctx.end + tail.length, after: ctx.after.slice(tail.length)};
}

// 正規表現の中で、文字をそのまま探す
const escapeRegExp = text => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

// 語句の候補を語句の途中（green| bracelet）で選んだとき: カーソルの後ろに続く語句の残り（bracelet。次のカンマ・改行まで）を、選んだ語句が
// 語として含むなら（green jade bracelet。末尾でなくてもよい）、残りも置き換える（語句ごと選んだ語句にする）。含まなければ、残りは別の語句の
// まま（green shirt → green shirt, bracelet）
function withPhraseRest(ctx, item) {
    const rest = ctx.after.split(/[,\n]/)[0];
    const words = rest.trim();
    if (item.kind !== 'phrase' || !words || !new RegExp(`(?<!\\w)${escapeRegExp(words)}(?!\\w)`, 'i').test(item.phrase)) return ctx;
    return {...ctx, end: ctx.end + rest.length, after: ctx.after.slice(rest.length)};
}

function accept(item) {
    const {el} = state.suggest;
    if (item.kind === 'name') {
        // kind の窓の名前: 欄の文字を、選んだ名前（kind の名前か辞書のタグ）にする（続けて候補は出さない）。
        // 今ある kind なら chosen で、その kind の前後の決まりと排他制限も窓に入れる
        el.value = item.name;
        el.setSelectionRange(el.value.length, el.value.length);
        hideSuggestions();
        item.chosen?.();
        return;
    }
    const ctx = withPhraseRest(withWordTail(state.suggest.ctx), item);
    const field = item.key && el.dataset.key === '' ? state.editor.fields.find(f => f.dataset.key === item.key) : null;
    if (field && (item.kind === 'keyed' || item.kind === 'key')) {
        acceptIntoField(el, ctx, field, item);
        return;
    }
    if (item.kind === 'keyed' && el.tagName === 'TEXTAREA') {
        // 打ちかけの文字を消し、同じキーの行へ足す（無ければ行を足す）
        const without = el.value.slice(0, ctx.queryStart) + el.value.slice(ctx.end);
        el.value = addPhrase(without.split('\n').filter(line => line.trim()).join('\n'), item.key, item.phrase);
        el.setSelectionRange(el.value.length, el.value.length);
    } else if (item.kind === 'keyed') {
        el.value = `${item.key}: ${item.phrase}`;  // 1行の欄は「キー: 語句」の1行
    } else {
        const text = {
            key: () => `${item.key}: `,
            phrase: () => phraseBefore(el.value, ctx.queryStart) + item.phrase + phraseAfter(ctx.after),
            word: () => item.word + wordSeparator(ctx.after),
            line: () => item.phrase,
        }[item.kind]();
        // 候補を出すために2つ続けたスペースは、1つにまとめる。範囲を選んでいれば、選んだ文字も置き換える（文の途中で選んだ文は、行の頭から）
        el.setRangeText(text, item.from ?? (calledBySpaces(ctx) ? ctx.queryStart - 1 : ctx.queryStart), ctx.end, 'end');
    }
    el.dispatchEvent(new Event('input'));
}

// 打ちかけがある（「.」で終えた所は、文を書き終えたと見て打ちかけにしない）
const typing = ctx => Boolean(ctx.query) && !ctx.query.endsWith('.');

// 候補が出ているときのキー操作。Enter は打ちかけがあるか ↑↓ で選んだとき、action の文の続きを出しているときだけ確定
// （改行を邪魔しない。「.」の後の Enter は改行）
function handleSuggestKey(event) {
    const s = state.suggest;
    if (!s || s.el !== event.target) return false;
    if (event.key === 'ArrowDown' && s.active === s.items.length - 1) {
        // 一番下で ↓: 候補を閉じ、ふつうの ↓ としてカーソルを下の行へ動かす
        hideSuggestions();
        return false;
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        moveActive(event.key === 'ArrowDown' ? 1 : -1);
    } else if (event.key === 'Tab' || (event.key === 'Enter' && !event.shiftKey && (typing(s.ctx) || s.moved || s.items[0].continuing))) {
        accept(s.items[s.active]);
    } else if (event.key === 'Escape') {
        hideSuggestions();
    } else {
        return false;
    }
    event.preventDefault();
    return true;
}

function refreshWords() {
    clearTimeout(refreshWords.timer);
    refreshWords.timer = setTimeout(() => {
        getJson('/get_dictionary')
            .then(applyDictionary)
            .catch(e => console.warn('辞書を読めません', e));
    }, 100);
}

// 辞書を受け取る（/get_dictionary と、共用辞書を書き換えた API の応答）。kind が変われば ⚠ を付け直す
function applyDictionary(body) {
    const groupsChanged = JSON.stringify(body.groups) !== JSON.stringify(state.groups);
    state.phrases = body.phrases;
    state.words = body.words;
    state.sentences = body.sentences;
    state.groups = body.groups;
    state.defaultSections = body.default_sections;
    if (!state.loaded) {
        // プロジェクトを開く前でも、共用辞書の画面で確定タグと固定の段落を使う
        state.templates = body.templates;
        state.fixedSections = body.fixed_sections;
        state.autoKeys = body.auto_keys;
    }
    fillMoveKeys();
    if (groupsChanged && state.loaded) rerenderRows();
    document.dispatchEvent(new CustomEvent('pictag:dictionary'));
}

// ---- 表 ----

// 段落の見出し: 左端の ◀（列を細く畳む）と、名前（固定でない段落はダブルクリックで改名、× で外す）。畳んだ列は ▶ だけ。
// action には ⇄（文の動詞の形をそろえる）
function sectionHeadHtml(s) {
    const name = escapeHtml(s);
    if (state.foldedSections.has(s)) {
        return `<th class="folded" data-section="${name}">` +
            `<button type="button" class="fold-section" title="${name} を開く" aria-label="${name} を開く">▶</button></th>`;
    }
    const label = state.fixedSections.includes(s)
        ? `<span class="section-name fixed">${name}</span>`
        : `<span class="section-name" title="ダブルクリックで改名">${name}</span>` +
          `<button type="button" class="remove-section" title="この段落を表から外す" aria-label="${name} を外す">×</button>`;
    const verbs = s === 'action'
        ? '<button type="button" class="verb-forms" title="文の動詞の形（is doing / does）を、動詞ごとに多い方にそろえる（一覧で確かめてから入れる）" ' +
          'aria-label="動詞の形をそろえる">⇄</button>'
        : '';
    return `<th data-section="${name}"><div class="section-head">` +
        `<button type="button" class="fold-section" title="この列を畳む" aria-label="${name} を畳む">◀</button>${label}${verbs}</div></th>`;
}

// サムネイルの見出し: 右端の ▶ で1.5倍に広げ、◀ で元の大きさに戻す。titleは欄の上の1行の説明
function thumbHeadHtml() {
    const [mark, title] = state.thumbZoomed ? ['◀', 'サムネイルを元の大きさに戻す'] : ['▶', 'サムネイルを 1.5 倍に広げる'];
    return `<th class="thumb-head" title="${escapeHtml(thumbLineTitle())}"><div class="section-head">サムネイル` +
        `<button type="button" class="thumb-zoom" title="${title}" aria-label="${title}">${mark}</button></div></th>`;
}

// サムネイルの欄の上の1行の説明: トークン数/上限（押すと行を選ぶ）と、qwen版・muse版なら下書きのボタン（左から🔄🎲📝🪙）
function thumbLineTitle() {
    const tokens = '上の1行: キャプションのトークン数/上限（押すと行を選ぶ。サムネイルの下の空きも）';
    if (!state.canDraft) return tokens;
    const n = state.draftSamples;
    return `${tokens} | 🔄🎲📝🪙: ${state.drafter === 'muse' ? 'muse' : 'Qwen（ComfyUI）'}に下書きを頼む。` +
        `選んだ${n}行のうち${state.draftExamples}行を見本に、残りの行からよく使う語句を渡す（見本が足りなければ、` +
        `公開の例（映画の場面）で補う）。🔄📝: 同じマークの行（単語①と複数★の両方 → 単語①だけ・複数★だけを同じ数ずつ → ` +
        `単語① → 複数★ → 排他A）を先に、足りなければランダムに${n}行 / 🎲🪙: ほかの行からランダムに${n}行。` +
        `🔄🎲は答えで欄を上書きする（答えにあるキーと文は入力があっても置き換え、外れる単語のマークの語句は残す。` +
        `変わる前の入力はpreview_lstに残す） / 📝🪙は答えを${answerLabel()}に入れるだけ（あとで${answerLabel()}の←applyで欄に入れる）`;
}

function headHtml() {
    return [
        thumbHeadHtml(),
        '<th>マーク</th>',
        ...state.sections.map(sectionHeadHtml),
        sideHeadHtml(),
    ].join('');
}

const PREVIEW_TITLE = '書き出すキャプション（保存したときの文面。読むだけ）';
const SIDE_TITLES = {preview: PREVIEW_TITLE,
    preview_lst: '🔄🎲か←applyで欄が変わる前の入力（キャプションの形。読むだけ。1つだけ残す）。←applyを0.7秒長押しすると、その入力に戻す'};

// 下書きを頼む先の名前（--museならmuse、--qwenならQwen）と、その答えを出す右端の列の名前（中の名前はどちらもhint_by_qwen）
const drafterName = () => (state.drafter === 'muse' ? 'muse' : 'Qwen');
const answerLabel = () => (state.drafter === 'muse' ? 'hint_by_muse' : 'hint_by_qwen');
// 右端の列の見出しのボタンの名前とtitle（hint_by_qwenは、--museならhint_by_muse・museが返した文面）
const sideLabel = view => (view === 'hint_by_qwen' ? answerLabel() : view);
const sideTitle = view => (view === 'hint_by_qwen'
    ? `${drafterName()}が返した文面（読むだけ。🔄🎲📝🪙で作る）。←applyを0.7秒長押しすると、答えで欄を上書きする` : SIDE_TITLES[view]);

// 右端の列に出せるもの: preview。qwen版・muse版はhint_by_qwen・preview・preview_lst
const sideViews = () => (state.canDraft ? ['hint_by_qwen', 'preview', 'preview_lst'] : ['preview']);
// 今出しているもの（選んだものが出せなければ先頭）
const sideView = () => (sideViews().includes(state.sideView) ? state.sideView : sideViews()[0]);

// 右端の列の見出し: 出せるものが2つ以上なら切り替えボタン（押している方がon）、previewだけなら文字だけ。右端の◀で列を畳む。
// 畳んだ列は「hint ▶」だけ（押すと開く。見ることが少ないので、最初は畳む）
function sideHeadHtml() {
    if (state.sideFolded) {
        return '<th class="hint-head side-folded"><button type="button" class="fold-side" title="右端の列（previewなど）を開く" ' +
            'aria-label="右端の列を開く">hint ▶</button></th>';
    }
    const views = sideViews();
    const fold = '<button type="button" class="fold-side" title="この列を畳む" aria-label="右端の列を畳む">◀</button>';
    if (views.length === 1) {
        return `<th class="hint-head" title="${PREVIEW_TITLE}"><div class="section-head"><span class="side-name">preview</span>${fold}</div></th>`;
    }
    const button = view => `<button type="button" class="side-view${sideView() === view ? ' on' : ''}" ` +
        `data-view="${view}" title="${sideTitle(view)}">${sideLabel(view)}</button>`;
    return `<th class="hint-head"><div class="section-head">${views.map(button).join('')}${fold}</div></th>`;
}

// 文末の「.」を外す（action の文は確定すると「.」で終わる。単語のマークの語句とは「.」を外して比べる）
const withoutPeriod = text => text.trim().replace(/\.$/, '').trim();

// 単語のマークの語句 pattern が入力の語句 phrase に合うか（* は何文字でも、ほかは文字のまま）。marks.py の matches_pattern と同じ
function matchesPattern(pattern, phrase) {
    const [p, t] = [withoutPeriod(pattern), withoutPeriod(phrase)];
    if (!p.includes('*')) return p === t;
    return new RegExp(`^${p.split('*').map(s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('.*')}$`).test(t);
}

// 単語のマークの段落の「どの段落でも」（marks.pyのANY。段落の名前には使えない）
const ANY_SECTION = 'any';

// 単語のマークの設定mが、段落sectionのキーkey（キーなしは文の行）の語句phraseに当たるか: A, Bを除いた名前が同じ段落の、
// そのキーの語句に合う。anyは、どの段落・どのキーの語句でも合えば当たる。marks.pyのmark_hitsと同じ
const markHits = (m, section, key, phrase) => (m.section === ANY_SECTION || (key === m.key && baseName(section) === m.section))
    && matchesPattern(m.phrase, phrase);

// 行に付く単語のマーク（番号）: 当たる語句（markHits）がその行にあれば付く。marks.pyのauto_marks_ofと同じ
function autoMarksOf(row) {
    const phrases = state.sections.flatMap(s => (row.texts[s] || '').split('\n').map(parseLine)
        .flatMap(line => line.phrases.map(phrase => [s, line.key, phrase])));
    return state.autoMarks.flatMap((m, i) => (m && phrases.some(([s, key, phrase]) => markHits(m, s, key, phrase)) ? [i] : []));
}

const keyLabel = key => key || '（キーなし）';
const ANY_KEY_LABEL = '（どのキーも・文も）';  // anyのキーの欄（キーは見ないので、選べない1つだけ）

// 単語のマークの設定（段落 / キー / 語句。anyはキーを見ないので、段落 / 語句）
const autoMarkSetting = m => (m.section === ANY_SECTION ? `${m.section} / ${m.phrase}` : `${m.section} / ${keyLabel(m.key)} / ${m.phrase}`);

// 単語のマークの説明（帯のボタンの title）
function autoMarkTitle(i) {
    const label = state.markChoices.auto[i];
    const m = state.autoMarks[i];
    return m ? `${label} ${autoMarkSetting(m)}（右クリックで変える）` : `${label}（右クリックで、段落・キー・語句を選ぶ）`;
}

// マークの欄: 縦長の4列×12行。左から排他（A〜Lのどれか1つ）、複数（★●▲■◆♥♣♠◇♡♧♤）、単語（①〜⑫と⑬〜㉔。
// 入力から付く。押すとその語句を入れ、マウスを載せると設定だけ見える。語句を決めていない番号は何も出さない）
// ボタンは番号を持ち、記号を見せる（大きい画像の窓の、画像の下のマークも同じボタン）
const markButton = (kind, mark, label, on) =>
    `<button type="button" class="mark-btn${on ? ' on' : ''}" data-kind="${kind}" data-mark="${mark}">${escapeHtml(label)}</button>`;

function marksHtml(row) {
    const one = state.markChoices.one.map((label, i) => markButton('one', i, label, row.mark === i)).join('');
    const many = state.markChoices.many.map((label, i) => markButton('many', i, label, row.marks.includes(i))).join('');
    const on = autoMarksOf(row);
    const setting = i => (state.autoMarks[i] ? ` title="${escapeHtml(autoMarkSetting(state.autoMarks[i]))}"` : '');
    const auto = state.markChoices.auto.map((label, i) =>
        `<span class="mark-auto${on.includes(i) ? ' on' : ''}" data-mark="${i}"${setting(i)}>${escapeHtml(label)}</span>`).join('');
    return `<td class="marks"><div class="mark-grid">${one}${many}${auto}</div></td>`;
}

// マークの絞り込みに合うか: 何も押していなければ全部。印のボタンを押していれば、押した印のどれかがある行。
// ☓ を押していれば、その印（左端の ☓ はその段の印すべて）が無い行（☓ は全部に掛ける）
function matchesFilter(row) {
    const kinds = ['one', 'many', 'auto'];
    if (kinds.every(kind => !state.filter[kind].size && !state.without[kind].size)) return true;
    const marks = {one: row.mark === null ? [] : [row.mark], many: row.marks, auto: autoMarksOf(row)};
    const pressed = kinds.filter(kind => state.filter[kind].size);
    const any = !pressed.length || pressed.some(kind => [...state.filter[kind]].some(m => marks[kind].includes(m)));
    return any && kinds.every(kind => [...state.without[kind]].every(m => (m === 'none' ? !marks[kind].length : !marks[kind].includes(m))));
}

// 右端の列の欄（preview・hint_by_qwen・preview_lst）: 読むだけ（編集できず、保存やキャプションに影響しない）。折り返さず（長い行は
// 横にスクロールして見る）、縦は全部の行を出す（高さは中身に合わせる）
const sideTextarea = (text, label) => `<textarea readonly rows="1" wrap="off" aria-label="${label}">${escapeHtml(text)}</textarea>`;

// previewの欄: 書き出すキャプションの全文。入力の無い行は空
function previewHtml(row) {
    if (!row.caption) return '<td class="hint"></td>';
    return `<td class="hint">${sideTextarea(row.caption, 'preview')}</td>`;
}

// ←apply（hint_by_qwen・preview_lstの欄の1行上）の説明と、短く押したときの知らせ。その行を書いている間は押せない
const applyTitle = (row, source) => (state.draftBusy.has(row.index) ? `${drafterName()}が書いています` : source === 'answer'
    ? `0.7秒長押しで、${answerLabel()}の答えで、この行の欄を上書きする（🔄と同じく、答えにあるキーと文は入力があっても置き換え、` +
      '外れる単語のマークの語句は残す。変わる前の入力はpreview_lstに残す）'
    : '0.7秒長押しで、この行の欄をpreview_lstの入力に戻す（戻す前の入力がpreview_lstに入る）');
const applyHint = source => (source === 'answer' ? `0.7秒長押しすると、${answerLabel()}の答えで、この行の欄を上書きします`
    : '0.7秒長押しすると、この行の欄をpreview_lstの入力に戻します');

function applyButtonHtml(row, source) {
    const busy = state.draftBusy.has(row.index);
    return `<div class="apply-line"><button type="button" class="apply-btn hold" data-source="${source}" ` +
        `title="${applyTitle(row, source)}"${busy ? ' disabled' : ''}>←apply</button></div>`;
}

// hint_by_qwenの欄: Qwen・museが返した文面のまま。1行上の←applyで、答えで欄を上書きする。答えの無い行は空
function draftHintHtml(row) {
    if (!row.draft_hint) return '<td class="hint"></td>';
    return `<td class="hint">${applyButtonHtml(row, 'answer')}${sideTextarea(row.draft_hint, answerLabel())}</td>`;
}

// preview_lstの欄: 🔄🎲・←applyで欄が変わる前の入力（キャプションの形。1つだけ）。1行上の←applyで、その入力に戻す。
// 残していない行は空（残したのが空の入力なら、空の欄と←apply）
function lastHtml(row) {
    if (row.last_caption === null || row.last_caption === undefined) return '<td class="hint"></td>';
    return `<td class="hint">${applyButtonHtml(row, 'last')}${sideTextarea(row.last_caption, 'preview_lst')}</td>`;
}

const SIDE_HTML = {hint_by_qwen: draftHintHtml, preview: previewHtml, preview_lst: lastHtml};
// 右端の列の欄（畳んでいれば空）
const sideHtml = row => (state.sideFolded ? '<td class="hint side-folded"></td>' : SIDE_HTML[sideView()](row));

// 右端の列の欄の高さを中身に合わせる（CSSのfield-sizingが効かないブラウザ向け。先に全部読んでから書き、描き直しを1回にする）
function fitHints(root) {
    if (!root || CSS.supports('field-sizing', 'content')) return;
    const areas = [...root.querySelectorAll('td.hint textarea')];
    const heights = areas.map(el => el.scrollHeight);
    areas.forEach((el, i) => {
        if (heights[i]) el.style.height = `${heights[i] + 2}px`;  // 見えていない（0）ときは触らない
    });
}

// 畳んだもの（kind: sectionsは段落の列）を、プロジェクトごとにブラウザに覚える
const foldedKey = (kind, name = state.projectName) => `pictag:folded-${kind}:${name}`;

function loadFolded(kind) {
    try {
        return new Set(JSON.parse(localStorage.getItem(foldedKey(kind)) || '[]'));
    } catch {
        return new Set();
    }
}

function saveFolded(kind, names) {
    try {
        localStorage.setItem(foldedKey(kind), JSON.stringify([...names]));
    } catch {
        // 覚えられなくても、畳む・開くはできる
    }
}

// 右端の列に出すもの（hint_by_qwen / preview / preview_lst）も、プロジェクトごとにブラウザに覚える
const sideViewKey = (name = state.projectName) => `pictag:side-view:${name}`;

function loadSideView() {
    try {
        return localStorage.getItem(sideViewKey()) || '';  // 出せないもの（空も）はsideView()が先頭に置き換える
    } catch {
        return '';
    }
}

function saveSideView() {
    try {
        localStorage.setItem(sideViewKey(), state.sideView);
    } catch {
        // 覚えられなくても、切り替えはできる
    }
}

// 右端の列を畳んでいるかも、プロジェクトごとにブラウザに覚える（覚えていなければ畳む）
const sideFoldedKey = (name = state.projectName) => `pictag:side-folded:${name}`;

function loadSideFolded() {
    try {
        return localStorage.getItem(sideFoldedKey()) !== 'off';
    } catch {
        return true;
    }
}

function saveSideFolded() {
    try {
        localStorage.setItem(sideFoldedKey(), state.sideFolded ? 'on' : 'off');
    } catch {
        // 覚えられなくても、畳む・開くはできる
    }
}

// サムネイルを広げているかも、プロジェクトごとにブラウザに覚える
const thumbZoomKey = (name = state.projectName) => `pictag:thumb-zoom:${name}`;

function loadThumbZoom() {
    try {
        return localStorage.getItem(thumbZoomKey()) === 'on';
    } catch {
        return false;
    }
}

function saveThumbZoom() {
    try {
        localStorage.setItem(thumbZoomKey(), state.thumbZoomed ? 'on' : 'off');
    } catch {
        // 覚えられなくても、広げる・戻すはできる
    }
}

// プロジェクトごとにブラウザに覚えたもの（畳んだ段落の列・右端の列に出すもの・右端の列を畳んだか・サムネイルの大きさ）を、改名した名前へ移す
function moveRemembered(from, to) {
    const keys = name => [foldedKey('sections', name), sideViewKey(name), sideFoldedKey(name), thumbZoomKey(name)];
    const targets = keys(to);
    try {
        keys(from).forEach((key, i) => {
            const value = localStorage.getItem(key);
            if (value === null) return;
            localStorage.setItem(targets[i], value);
            localStorage.removeItem(key);
        });
    } catch {
        // 覚えられなくても改名はできる（畳んだものなどは初めの形に戻る）
    }
}

// 段落の列を畳む・開く（見出しの ◀ / ▶）。編集中の欄は先に確定し、表を描き直す
// 段落の列を畳む・開く。描き直すとほかの列の幅が変わって行の高さが変わるので、行 index（既定は見えていた最初の行。
// 上が切れていない行）を、押す前と同じ位置に見せ直す
function toggleSection(section, index = null) {
    commitEdit();
    const anchor = index === null ? firstWholeRow() : rowElement(index);
    const gap = anchor ? belowHead(anchor) : 0;
    if (state.foldedSections.has(section)) state.foldedSections.delete(section);
    else state.foldedSections.add(section);
    saveFolded('sections', state.foldedSections);
    renderTable();
    if (anchor) showRowBelowHead(Number(anchor.dataset.index), gap);
}

// 畳んだ列の欄をクリック: 列を開いて、その欄の編集を始める（クリックした行は、押す前と同じ位置に）
function openSection(section, index) {
    toggleSection(section, index);
    startEdit(rowElement(index).querySelector(`td.cell[data-section="${CSS.escape(section)}"]`));
}

// サムネイルを広げる・戻す（見出しの ▶ / ◀）。表は描き直さず、見出しと大きさ・借りる幅だけを変える
function toggleThumbZoom() {
    state.thumbZoomed = !state.thumbZoomed;
    saveThumbZoom();
    $('gridHead').innerHTML = headHtml();
    zoomThumbnails();
}

// 列の見出しの下端（画面上の位置。見出しのセルは表の上に張り付く）
const headBottom = () => $('gridHead').querySelector('th').getBoundingClientRect().bottom;

// 見えている範囲で、上が切れていない最初の行（無ければ、一番上に見えている行）
function firstWholeRow() {
    const top = headBottom();
    const bottom = $('imagesView').getBoundingClientRect().bottom;
    const rows = [...$('gridBody').rows].filter(tr => tr.getBoundingClientRect().height > 0);
    return rows.find(tr => tr.getBoundingClientRect().top >= top - 0.5 && tr.getBoundingClientRect().top < bottom)
        || rows.find(tr => tr.getBoundingClientRect().bottom > top);
}

// 行の上端の、列の見出しの下端からの距離（px）
const belowHead = tr => tr.getBoundingClientRect().top - headBottom();

// 行を、列の見出しの下端から gap だけ下に見せる（表の端で届かないときは、届くところまで）
function showRowBelowHead(index, gap) {
    const tr = rowElement(index);
    if (tr) $('imagesView').scrollTop += belowHead(tr) - gap;
}

// 最後に書き換えた行（書き換えた時刻がいちばん新しい行。記録が無ければ undefined）
const lastEditedRow = () => state.rows.reduce((last, r) => (r.edited_at && (!last || r.edited_at > last.edited_at) ? r : last), undefined);

// 📍（語句の操作の右。すぐ右に💯）を描き直す: 書き換えた行が無ければ押せない。説明に行先の画像の名前
function paintResumeButton() {
    const row = lastEditedRow();
    $('resumeButton').disabled = !row;
    $('resumeButton').title = row ? `続きへ: 最後に書き換えた行（${row['サムネイル']}）を見せる`
        : '続きへ: 書き換えた行はまだありません（書き換えると、ここから戻れます）';
}

// 📍: 最後に書き換えた行を、列の見出しのすぐ下に見せる。絞り込みなどで隠れていれば、絞り込みは変えずに知らせるだけ
function resume() {
    commitEdit();
    const row = lastEditedRow();
    if (!row) return;
    const tr = rowElement(row.index);
    if (!tr || tr.getBoundingClientRect().height === 0) {
        setStatus(`${row['サムネイル']}（最後に書き換えた行）は、絞り込みか「削除済み表示」で隠れています`, 'warn');
        return;
    }
    showRowBelowHead(row.index, 0);
}

// 💯（📍のすぐ右）: 表に見えている行（絞り込みに合う行）のうち、トークン数が100以上の一番下の行（無ければundefined）
const TOKEN_JUMP_MIN = 100;
const lowestLongRow = () => visibleIndexes().map(i => state.byIndex.get(i)).filter(r => r.tokens >= TOKEN_JUMP_MIN).pop();

// 💯を描き直す: 当てはまる行が無ければ押せない。説明に行先の画像の名前（入力・トークン数・絞り込み・削除済み表示が変わるたび）
function paintTokenJumpButton() {
    const row = lowestLongRow();
    $('tokenJumpButton').disabled = !row;
    $('tokenJumpButton').title = row ? `トークン数が${TOKEN_JUMP_MIN}以上の一番下の行（${row['サムネイル']}）を見せる`
        : `表に見えている行に、トークン数が${TOKEN_JUMP_MIN}以上の行はありません`;
}

// 💯: その行を、列の見出しのすぐ下に見せる（入力中に押されたら、送った入力のトークン数が戻ってから行先を決める）
async function jumpToLongRow() {
    commitEdit();
    await settled();
    const row = lowestLongRow();
    if (row) showRowBelowHead(row.index, 0);
}

// 右端の列の中身を切り替える（見出しのhint_by_qwen / preview / preview_lst）。編集中の欄は先に確定し、表を描き直す
// 行ごとに高さが違うので、見えていた最初の行（上が切れていない行）を、押す前と同じ位置に見せ直す
function switchSideView(view) {
    commitEdit();
    const anchor = firstWholeRow();
    const gap = anchor ? belowHead(anchor) : 0;
    state.sideView = view;
    saveSideView();
    renderTable();
    if (anchor) showRowBelowHead(Number(anchor.dataset.index), gap);
}

// 右端の列を畳む・開く（見出しの「hint ▶」/ ◀）。編集中の欄は先に確定し、表を描き直す
// 畳む・開くと行の高さが変わるので、見えていた最初の行（上が切れていない行）を、押す前と同じ位置に見せ直す
function toggleSide() {
    commitEdit();
    const anchor = firstWholeRow();
    const gap = anchor ? belowHead(anchor) : 0;
    state.sideFolded = !state.sideFolded;
    saveSideFolded();
    renderTable();
    if (anchor) showRowBelowHead(Number(anchor.dataset.index), gap);
}

// サムネイルの欄の上の1行: 「トークン数/上限」（超えれば赤。マウスを載せると書き出す文面。ファイル名はサムネイルのtitle）と、
// qwen版・muse版なら「|」の右に下書きのボタン（🔄🎲📝🪙を横に並べる）。画像とボタンの外を押すと行を選ぶ
const thumbLineHtml = row => `<div class="thumb-line">${tokensHtml(row)}` +
    `${state.canDraft ? `<span class="thumb-sep">|</span>${draftButtonsHtml(row)}` : ''}</div>`;

function tokensHtml(row) {
    const known = row.tokens !== null && row.tokens !== undefined;
    const over = known && row.tokens > state.tokenLimit;
    return `<span class="tokens${over ? ' over' : ''}" title="${escapeHtml(row.caption || '（空）')}">${known ? row.tokens : '—'}/${state.tokenLimit}</span>`;
}

// 見本になる行か（削除済みでなく、キャプションがあり、actionの行が空行を除いてstate.draftSparseLinesより多い。draft.pyのis_sparse）
const isSample = row => !row.is_dead && Boolean(row.caption)
    && (row.texts.action || '').split('\n').filter(line => line.trim()).length > state.draftSparseLines;

// 下書きのボタン（左から🔄🎲📝🪙）: 見本の選び方（mark_〜は同じマークの行を先に、random_〜はほかの行からランダムに）と、
// 答えの入れ方（〜_overwriteは答えで欄を上書きし、〜_draftは答えをhint_by_qwenに入れるだけ。あとで←applyで上書きする）の2×2
const DRAFT_BUTTONS = [['mark_overwrite', '🔄'], ['random_overwrite', '🎲'], ['mark_draft', '📝'], ['random_draft', '🪙']];
const DRAFT_MARKS = Object.fromEntries(DRAFT_BUTTONS);

// 下書きのボタン（qwen版・muse版だけ。サムネイルの欄の上の1行）: 選ぶ行の数（state.draftSamples）だけ選び、そのうち
// state.draftExamples行を見本に、残りの行からよく使う語句を渡す。見本が足りなければ、足りない分は公開の例（映画の場面）で
// 補う（何行補うかはtitle）。書いている間は、押した方が⏳で、どれも押せない
function draftButtonsHtml(row) {
    const busy = state.draftBusy.get(row.index);
    const n = state.draftSamples;
    const k = state.draftExamples;
    const count = state.rows.filter(isSample).length - (isSample(row) ? 1 : 0);
    const short = count < k ? `。見本にできる行（actionが${state.draftSparseLines + 1}行以上）が${count}行なので、` +
        `公開の例（映画の場面）を${Math.min(k - count, state.draftPublic)}行足す` : '';
    const source = mode => (mode.startsWith('random_') ? `ほかの行からランダムに${n}行` : '同じマークの行（単語①と複数★の両方 → ' +
        `単語①だけ・複数★だけを同じ数ずつ → 単語① → 複数★ → 排他A）を先に、足りなければランダムに${n}行`);
    const does = mode => (mode.endsWith('_overwrite')
        ? '欄を上書きする。答えにあるキーと文は入力があっても置き換え、外れる単語のマークの語句は残す。変わる前の入力はpreview_lstに残す'
        : `下書きを作り、答えを${answerLabel()}に入れるだけ。欄は変えず、あとで${answerLabel()}の←applyで欄に入れる`);
    const button = ([mode, mark]) => {
        const ready = !row.is_dead && !busy;
        const title = busy === mode ? `${drafterName()}が書いています` : row.is_dead ? '元の画像がありません'
            : `${drafterName()}で、この行の${does(mode)}（${source(mode)}を選び、${k}行を見本に、残りの行からよく使う語句を渡す${short}）`;
        return `<button type="button" class="draft-btn" data-mode="${mode}" title="${title}"${ready ? '' : ' disabled'}>` +
            `${busy === mode ? '⏳' : mark}</button>`;
    };
    return `<span class="draft-buttons">${DRAFT_BUTTONS.map(button).join('')}</span>`;
}

// 下書きのボタン（🔄🎲📝🪙）と←applyだけを描き直す（キャプションが変わると、見本にできる行の数も変わる。書いている行の←applyは
// 押せない）
function paintDraftButtons() {
    if (!state.canDraft) return;
    const trs = new Map([...$('gridBody').rows].map(tr => [Number(tr.dataset.index), tr]));
    for (const row of state.rows) {
        const tr = trs.get(row.index);
        const buttons = tr?.querySelector('td.thumb .draft-buttons');
        if (buttons) buttons.outerHTML = draftButtonsHtml(row);
        for (const apply of tr?.querySelectorAll('td.hint .apply-btn') ?? []) {
            apply.disabled = state.draftBusy.has(row.index);
            apply.title = applyTitle(row, apply.dataset.source);
        }
    }
}

// 🔄🎲📝🪙: Qwen（ComfyUI）かmuseに下書きさせる。🔄🎲は答えで欄を上書きし、📝🪙は答えをhint_by_qwenに入れるだけ（数秒。
// ComfyUIが初めてQwenを読むときは数十秒）
async function draftFill(index, mode) {
    commitEdit();
    const name = state.byIndex.get(index)['サムネイル'];
    state.draftBusy.set(index, mode);
    paintDraftButtons();
    setStatus(`${name}を${drafterName()}が書いています…`);
    try {
        const res = await postJson('/draft_fill', {row_index: index, mode});
        if (!res.success) {
            setStatus(res.message, 'error');
            return false;
        }
        replaceRow(res.row);
        // 公開の例で補ったときだけ、その数を添える（答えの見える所とpreview_lstは知っているので書かない）
        const samples = res.public ? `見本のうち${res.public}行は公開の例` : '';
        if (mode.endsWith('_draft')) {  // 欄は変えない（答えはサーバーがすぐ書く。保存は要らない）
            setStatus(`${name}の答えを${answerLabel()}に入れました（${samples ? `${samples}。` : ''}欄は変えていません。${answerLabel()}の←applyで欄に入れます）`, 'ok');
            return true;
        }
        const note = samples ? `（${samples}）` : '';
        if (!res.filled.length) {
            setStatus(`${name}: 入れられる答えがありませんでした${note}`, 'warn');
            return true;
        }
        setDirty(true);
        refreshWords();
        setStatus(`${name}の${res.filled.join('・')}を上書きしました${note}`, 'ok');
        return true;
    } finally {
        state.draftBusy.delete(index);
        paintDraftButtons();
    }
}

// ←apply（右端の列のhint_by_qwen・preview_lstの欄の1行上。0.7秒長押し）: hint_by_qwenなら答えで欄を上書きし（🔄と同じ）、
// preview_lstならその入力に戻す。どちらも、変わる前の入力をpreview_lstに残す（preview_lstの←applyは押すたびに入れ替わる）。
// その行をQwen・museが書いている間は入れない（答えが来たときに、入れたものを上書きしてしまうので）
async function applyDraft(index, source) {
    if (state.draftBusy.has(index)) return setStatus(`${drafterName()}が書き終わってから入れてください`, 'error');
    commitEdit();
    await settled();
    const name = state.byIndex.get(index)['サムネイル'];
    const res = await postJson('/apply_draft', {row_index: index, source});
    if (!res.success) return setStatus(res.message, 'error');
    replaceRow(res.row);
    if (!res.filled.length) return setStatus(`${name}: 変わる欄がありませんでした`, 'warn');
    setDirty(true);
    refreshWords();
    paintDraftButtons();  // キャプションが変わると、見本にできる行の数も変わる
    const how = source === 'answer' ? `${answerLabel()}の答えで上書きしました` : 'preview_lstの入力に戻しました';
    setStatus(`${name}の${res.filled.join('・')}を、${how}`, 'ok');
}

// 💯の右のボタンの説明の、見本の選び方と答えの入れ方（行のボタンと同じ）
const batchWay = mode => `${mode.startsWith('random_') ? 'ほかの行からランダムに' : '同じマークの行から'}見本を選んで下書きし、` +
    (mode.endsWith('_overwrite') ? '答えで欄を上書きする' : `答えを${answerLabel()}に入れる（欄は変えない）`);

// 💯の右の🔄🎲📝🪙と⏹を描き直す: 🔄🎲📝🪙は、行を選んでいて頼んでいないときだけ押せる（押した方は⏳）。⏹は頼んでいる間だけ。
// ボタンの下に、頼んでいる間は(実行中：今/全部)、終われば(終了：今/全部)（次に押すまで残す）。その右に、今選んでいる行の
// 頼む行（表示中で削除済みでない行）/選んだ行（選んでいないときは出さない）。頼んでいる間に行を選び直しても、進みは残る
function paintDraftBatch() {
    if (!state.canDraft) return;
    const run = state.draftRun;
    for (const button of $('draftBatch').querySelectorAll('button[data-mode]')) {
        const mode = button.dataset.mode;
        button.disabled = Boolean(run) || state.selected.size === 0;
        button.textContent = run?.mode === mode ? '⏳' : DRAFT_MARKS[mode];
        button.title = `選んだ行（表示中）に、上から1行ずつ${DRAFT_MARKS[mode]}と同じく、${batchWay(mode)}` +
            '（1行ずつ入れてから次の行を頼むので、見本は行ごとに選び直す）';
    }
    $('draftStopButton').disabled = !run || run.stop;
    $('draftStopButton').title = run?.stop ? '今の行が終わったら止めます' : '止める（頼んでいる行が終わったところで）';
    $('clearRowsButton').disabled = Boolean(run) || state.selected.size === 0;
    $('clearRowsButton').title = '0.7秒長押しで、選んだ行（表示中）のキャプションを、全部の段落で消す（マークは残す）';
    const shown = run || state.draftLastRun;
    const progress = shown ? `(${run ? '実行中' : '終了'}：${shown.cur}/${shown.all})` : '';
    const chosen = state.selected.size ? `${batchIndexes().length}/${state.selected.size}` : '';
    $('draftProgress').textContent = [progress, chosen].filter(Boolean).join(' ');
    $('draftProgress').title = '(実行中：今/全部) は、まとめて頼んでいる行の進み（終わると(終了：今/全部)で、次に押すまで残す）。' +
        '右は、今選んでいる行のうち、ボタンで頼む行（表示中で削除済みでない行）/選んだ行';
}

// 💯の右のボタンで扱う行: 選んだ行のうち、表示中で削除済みでない行（表の上から）
const batchIndexes = () => visibleIndexes().filter(i => state.selected.has(i) && !state.byIndex.get(i).is_dead);

// 💯の右の🔄🎲📝🪙: 選んだ行（表示中。削除済みは除く）に、上から1行ずつ、行のボタンと同じ処理で頼む。1行ずつ答えを入れてから
// 次の行を頼むので、次の行の見本は、入れた行も含めて選び直す。エラーならそこで止め、⏹なら頼んでいる行が終わったところで止める。
// ボタンの下に進み（(実行中：今/全部)。終わると(終了：今/全部)で、次に押すまで残す。paintDraftBatch）
async function draftBatch(mode) {
    const indexes = batchIndexes();
    if (!indexes.length || state.draftRun) return;
    const run = {mode, cur: 0, all: indexes.length, stop: false};
    state.draftRun = run;
    paintDraftBatch();
    try {
        for (const index of indexes) {
            if (run.stop) {
                setStatus(`${drafterName()}: ${run.all}行のうち${run.cur}行で止めました`, 'warn');
                return;
            }
            run.cur += 1;
            paintDraftBatch();
            if (!await draftFill(index, mode)) return;  // エラー（帯に出ている）なら、そこで止める
        }
        setStatus(`${drafterName()}: 選んだ${run.all}行を書き終えました`, 'ok');
    } finally {
        state.draftLastRun = run;
        state.draftRun = null;
        paintDraftBatch();
    }
}

// ⏹: 頼んでいる行が終わったところで止める（頼んでいる最中の1行は取り消さない）
function stopDraftBatch() {
    if (!state.draftRun) return;
    state.draftRun.stop = true;
    paintDraftBatch();
    setStatus(`${drafterName()}: 頼んでいる行が終わったら止めます`);
}

// 🧹（⏹の右）: 選んだ行（表示中。削除済みは除く）のキャプションを、全部の段落で消す（マークは残す）。見本に引っ張られた
// 行を消して頼み直すため。Qwen・museが書いている間は消さない（答えが来たときに、消した行へ入れてしまうので）
async function clearRows() {
    const rows = batchIndexes();
    if (!rows.length || state.draftRun) return;
    if (state.draftBusy.size) return setStatus(`${drafterName()}が書き終わってから消してください`, 'error');
    commitEdit();
    await settled();
    const res = await postJson('/clear_rows', {rows});
    if (!res.success) return setStatus(res.message, 'error');
    setDirty(true);
    await refreshTable();
    setStatus(`選んだ${rows.length}行のキャプションを消しました（マークは残しています）`, 'ok');
}

// その行の 👀 の選択肢: 人物の種類（A, B を除いた名前）ごとに、その行で入力のある段落が2つ以上ならその段落（guy A, guy B）、
// ほかは種類の名前（guy）だけ（入力のある段落が1つの種類は、キャプションも A, B を除いた名前で書き出す）。
// 選ぶ元は、サーバーの選択肢（第三者と、種類の名前・段落の名前の全部）
function rowPovChoices(row) {
    const [third, ...people] = state.viewChoices.pov;
    const nameOf = choice => choice.phrase.replace(/ POV$/, '');
    const present = state.sections.filter(s => !state.fixedSections.includes(s)
        && (row.texts[s] || '').split('\n').some(line => parseLine(line).phrases.length));
    const bases = [...new Set(people.map(c => baseName(nameOf(c))))];
    return [third, ...bases.flatMap(base => {
        const written = present.filter(s => baseName(s) === base);
        const names = written.length >= 2 ? written : [base];
        return names.map(name => people.find(c => nameOf(c) === name)).filter(Boolean);
    })];
}

// view のボタン（各組の先頭の ☓ でその組の語句を消す）。押されている語句は on
// 🎥 は絵文字だけ、👀 は絵文字と A, B（女性・男性で色を変える）。語句はマウスを載せると見える
function choicesHtml(row) {
    const view = phrasesOfKey(row.texts.picture, 'view');
    const targeted = state.viewChoices.targeted || [];
    // ボタンの語句にあたる、入力の語句（close-up は後ろに対象の付いたもの（close-up face）も）。title にはこれを出す
    const current = phrase => view.find(p => p === phrase || (targeted.includes(phrase) && p.startsWith(`${phrase} `)));
    // classes: 絵文字だけのボタンは icon（☓ と同じ幅）、👀 の人物は female / male
    const button = (phrase, label, group, classes = []) => {
        const set = current(phrase);
        return `<button type="button" class="${['choice', ...classes, set ? 'on' : ''].filter(Boolean).join(' ')}" data-group="${group}" ` +
            `data-phrase="${escapeHtml(phrase)}" title="${escapeHtml(set || phrase)}" aria-label="${escapeHtml(phrase)}">${escapeHtml(label)}</button>`;
    };
    const clear = group => `<button type="button" class="choice clear" data-group="${group}" title="選択なし">☓</button>`;
    const emoji = state.viewChoices.camera_emoji || {};
    const camera = state.viewChoices.camera.map((phrases, g) =>
        `<span class="group">${clear(`camera${g}`)}` +
        `${phrases.map(p => button(p, emoji[p] || p.replace(/^from /, ''), `camera${g}`, emoji[p] ? ['icon'] : [])).join('')}</span>`);
    const pov = `<span class="group">${clear('pov')}` +
        `${rowPovChoices(row).map(c => button(c.phrase, [c.emoji, c.label].filter(Boolean).join(' '), 'pov', [c.tone, c.label ? '' : 'icon'])).join('')}</span>`;
    return `<div class="choices"><div class="choice-row camera"><span class="choice-label">🎥</span>${camera.join('')}</div>` +
        `<div class="choice-row pov"><span class="choice-label">👀</span>${pov}</div></div>`;
}

// pictureの列幅: 🎥の行を1行に並べた幅（最後のボタンの右端 + 10px）の66%。🎥のボタンは2段に折り返し、空けた幅は--picture-freeに
// 入れる（actionの幅はgiveSpareWidthが決める）。1行の幅は、行の中身（🎥と組）の幅と間を足して出す（折り返していても同じ）。
// ボタンは固定なので、表が見えているときに1回だけ測る
const PICTURE_SPARE = 10;
const PICTURE_SHARE = 0.66;

function fitPictureColumn() {
    if ($('grid').style.getPropertyValue('--picture-width')) return;
    const row = $('gridBody').querySelector('td.cell[data-section="picture"] .choice-row.camera');
    const td = row && row.closest('td');
    if (!td || td.getBoundingClientRect().width === 0) return;
    const items = [...row.children].map(el => el.getBoundingClientRect().width);
    const line = items.reduce((sum, w) => sum + w, 0) + parseFloat(getComputedStyle(row).columnGap) * (items.length - 1);
    const left = row.getBoundingClientRect().left - td.getBoundingClientRect().left;
    const border = parseFloat(getComputedStyle(td).borderRightWidth) || 0;
    const full = Math.ceil(left + line + PICTURE_SPARE + border);
    const width = Math.round(full * PICTURE_SHARE);
    $('grid').style.setProperty('--picture-width', `${width}px`);
    $('grid').style.setProperty('--picture-free', `${full - width}px`);
}

// サムネイルは正方形で、picture の欄のキーの名前の行とボタンの高さ（見えている行でいちばん低いもの）に合わせる。表を描くたびに測る
// 値の行（キーの名前の下）と、多くの行で空のキーの行（THUMB_UNCOUNTED_KEYS）の分では大きくしない（列を広げない）。pictureを
// 畳んでいるときは測らない（畳む前の大きさのまま）。大きさが変わると表の素の幅が変わるので、そのあと空いた幅を配り直す
const THUMB_UNCOUNTED_KEYS = ['overlay'];  // 0.6.18で足した、画像の上に描いた物のキー（数えるとサムネイルの欄が1行分広がる）
function fitThumbnails() {
    if (!state.foldedSections.has('picture')) {
        const heights = [...$('gridBody').querySelectorAll('td.cell[data-section="picture"]')]
            .filter(td => td.getBoundingClientRect().height > 0)
            .map(td => [...[...td.querySelectorAll('.text .key')].filter(el => !THUMB_UNCOUNTED_KEYS.includes(el.dataset.key)),
                ...td.querySelectorAll(':scope > .choices')]
                .reduce((sum, el) => sum + el.getBoundingClientRect().height + parseFloat(getComputedStyle(el).marginTop), 0));
        if (heights.length) state.thumbBase = Math.floor(Math.min(...heights));
    }
    zoomThumbnails();
    giveFreeWidth();
}

const THUMB_ZOOM = 1.5;     // ▶ で広げたときの大きさ（元の大きさの倍率）
const THUMB_DEFAULT = 96;  // 測れていないとき（picture を畳んだまま開いたとき）の大きさ（CSS の既定と同じ）

// サムネイルの大きさを入れる。広げているときは 1.5 倍にし、増えた幅は picture より右の畳んでいない列（開いている右端の列も）から
// 同じだけずつ借りる（--lend の分だけ各列の幅を下げる。段落は決まった幅で、残りは開いている右端の列が取るか、畳んでいれば
// giveFreeWidth で配るため）
function zoomThumbnails() {
    const base = state.thumbBase || THUMB_DEFAULT;
    const extra = state.thumbZoomed ? Math.round(base * (THUMB_ZOOM - 1)) : 0;
    const lenders = state.sections.filter(s => s !== 'picture' && !state.foldedSections.has(s)).length + (state.sideFolded ? 0 : 1);
    $('grid').style.setProperty('--thumb-size', `${base + extra}px`);
    $('grid').style.setProperty('--lend', `${lenders ? extra / lenders : 0}px`);
    giveSpareWidth();
}

// サムネイルの欄にまとめた、tokenの欄と下書きの欄（qwen版・muse版だけ）の幅
const TOKEN_COLUMN = 56;
const DRAFT_COLUMN = 28;
// actionの列: 220pxにpictureの空けた幅（--picture-free。測れていなければ0）を足した幅の100%（--action-extra = その幅 − 220px）。
// ACTION_SHAREを1より小さくすると縮め、空けた分はgirl Aからelseまでの列へ配る
const ACTION_BASE = 220;
const ACTION_SHARE = 1;

// まとめて空いた幅（actionを縮めているときは、actionの空けた分も）を、girl Aからelseまで（固定の段落を除く）の畳んでいない列に
// 等分して渡す（--spare）。
// 上の1行がサムネイルより広ければ、サムネイルの欄がその分広がるので、その分を引く（1行の幅は、描いた行でいちばん広いもの）。
// サムネイルの大きさを変えたときも配り直す（大きくなって1行が収まれば、その分も渡すので、表の幅は変わらない）。actionを
// 畳んでいるときは、actionの分は配らない。画像の画面を隠している間は測らない
function giveSpareWidth() {
    if ($('imagesView').hidden) return;
    const grid = $('grid');
    const natural = ACTION_BASE + (parseFloat(grid.style.getPropertyValue('--picture-free')) || 0);
    const action = Math.round(natural * ACTION_SHARE);
    grid.style.setProperty('--action-extra', `${action - ACTION_BASE}px`);
    const receivers = state.sections.filter(s => !state.fixedSections.includes(s) && !state.foldedSections.has(s)).length;
    const size = parseFloat(grid.style.getPropertyValue('--thumb-size')) || THUMB_DEFAULT;
    const line = Math.max(0, ...[...$('gridBody').querySelectorAll('td.thumb .thumb-line')].map(el => el.getBoundingClientRect().width));
    const fromAction = state.foldedSections.has('action') ? 0 : natural - action;
    const spare = TOKEN_COLUMN + (state.canDraft ? DRAFT_COLUMN : 0) + fromAction - Math.max(0, Math.ceil(line) - size);
    grid.style.setProperty('--spare', `${receivers && spare > 0 ? Math.floor(spare / receivers) : 0}px`);
}

// 右端の列を畳んでいるとき（「hint ▶」の幅）は、表を画面の幅いっぱいにし、空いた幅を picture から else までの畳んでいない列
// （action を除く）に等分して渡す（--give。端数は右端の列へ）。表の素の幅（渡す前・画面の幅に広げる前）を測って出す。
// 開いているときは右端の列が残りを取るので渡さない。画像の画面を隠している間は測らない（戻ったときに配り直す）
function giveFreeWidth() {
    if ($('imagesView').hidden) return;
    const grid = $('grid');
    grid.style.setProperty('--give', '0px');
    const receivers = state.sections.filter(s => s !== 'action' && !state.foldedSections.has(s)).length;
    if (!state.sideFolded || !receivers || !$('gridBody').rows.length) return;
    grid.classList.add('natural');
    const free = $('imagesView').clientWidth - grid.getBoundingClientRect().width;
    grid.classList.remove('natural');
    if (free > 0) grid.style.setProperty('--give', `${Math.floor(free / receivers)}px`);
}

// 列の幅を合わせる: picture の幅（1回だけ測る）→ 空いた幅を配る → サムネイル（picture の欄の高さに合わせ、そのあと配り直す）
function fitColumns() {
    fitPictureColumn();
    giveFreeWidth();
    fitThumbnails();
}

const choiceGroup = group => (group === 'pov' ? state.viewChoices.pov.map(c => c.phrase) : state.viewChoices.camera[Number(group.slice(6))]);

// copy all・paste if formatted・del areaの行（確定タグのある段落の欄の先頭。looks・placeの上。開いた入力欄でも残す）
const AREA_HINT = '0.7秒長押しすると、この欄の入力を全部消します';
const CLIPS_HTML = '<div class="clips">' +
    '<button type="button" class="copy-all" title="この欄の入力を全部、クリップボードへコピーします">copy all</button>' +
    '<button type="button" class="paste-formatted" title="クリップボードの全部の行が「キー: 語句」のときだけ、この欄の入力を置き換えます">' +
    'paste if formatted</button>' +
    '<button type="button" class="del-area hold" title="0.7秒長押しで、この欄の入力を全部消します">del area</button></div>';

// 欄の表示: 確定タグのキーを並びどおりに、入力欄と同じくキーの名前の下に値を出す。値の無いキーは名前だけ薄く、自動のキー（characters）は自動の値
// ほかの行（キーの無い文・確定タグに無いキー）は、あれば「その他:」の下に（最後のキーの値の続きに見えないように）。確定タグの無い段落（action・else）は行をそのまま
// 排他制限のkindの語句が2つ以上ある行には ⚠（CSS）。確定タグのある段落は、先頭にcopy all・paste if formatted・del areaの行
function cellHtml(section, row) {
    const keys = templateKeys(section);
    const byKey = phrasesByKey(row.texts[section]);
    const lineHtml = (line, keyed) => {
        const {key, phrases} = parseLine(line);
        if (state.autoKeys.includes(key)) return autoLineHtml(key, row);
        const conflict = key ? conflictOf(key, byKey[key] || []) : null;
        const classes = ['ln', phrases.length === 0 ? 'empty' : '', conflict ? 'conflict' : ''].filter(Boolean).join(' ');
        const title = conflict ? ` title="${escapeHtml(groupTitle(conflict, state.groups.indexOf(conflict)))}"` : '';
        const body = keyed ? keyValueHtml(key, phrases.length ? line.slice(line.indexOf(':') + 1).trim() : '') : escapeHtml(line.trimEnd());
        return `<div class="${classes}"${title}>${body}</div>`;
    };
    const lines = mergeTemplate(row.texts[section] || '', keys);
    const rest = lines.slice(keys.length).map(line => lineHtml(line, false));
    const others = keys.length && rest.length ? ['<div class="others">その他:</div>', ...rest] : rest;
    return (keys.length ? CLIPS_HTML : '') +
        `<div class="text">${[...lines.slice(0, keys.length).map(line => lineHtml(line, true)), ...others].join('')}</div>` +
        `${keys.includes('view') ? choicesHtml(row) : ''}`;
}

// キーの名前の行と、その下の値の行（名前の後ろの空白は、文字として読んだときに「key: value」になるように。data-keyは、
// サムネイルの大きさを測るときに使う）
const keyValueHtml = (key, value) => `<div class="key" data-key="${escapeHtml(key)}">${escapeHtml(key)}: </div>` +
    `${value ? `<div class="val">${escapeHtml(value)}</div>` : ''}`;

// 自動のキー（characters）の行。表示中の欄にも入力欄にも、同じ所に出す（書けない）
function autoLineHtml(key, row) {
    const value = row.characters || '';
    return `<div class="ln auto${value ? '' : ' empty'}" title="自動">${keyValueHtml(key, value)}</div>`;
}

// 段落の欄。畳んだ列は、入力があれば ● だけ（クリックで列を開いて編集を始める）
function cellTd(section, row) {
    const s = escapeHtml(section);
    if (!state.foldedSections.has(section)) return `<td class="cell" data-section="${s}">${cellHtml(section, row)}</td>`;
    const mark = (row.texts[section] || '').trim() ? '●' : '';
    return `<td class="cell folded" data-section="${s}" title="${s} を開いて書く">${mark}</td>`;
}

function rowHtml(row) {
    const name = row['サムネイル'];
    const classes = [row.is_dead ? 'dead' : '', state.selected.has(row.index) ? 'selected' : '',
        matchesFilter(row) ? '' : 'filtered'].filter(Boolean).join(' ');
    const cells = state.sections.map(s => cellTd(s, row)).join('');
    return `<tr data-index="${row.index}" data-name="${escapeHtml(name)}" class="${classes}">` +
        `<td class="thumb">${thumbLineHtml(row)}<img loading="lazy" src="/thumbnail/${encodeURIComponent(name)}" alt="" ` +
        `title="${escapeHtml(name)}"></td>${marksHtml(row)}${cells}${sideHtml(row)}</tr>`;
}

const rowElement = index => $('gridBody').querySelector(`tr[data-index="${index}"]`);

function renderTable() {
    $('gridHead').innerHTML = headHtml();
    $('gridBody').innerHTML = state.rows.map(rowHtml).join('');
    fitColumns();
    fitHints($('gridBody'));
    fillMoveSections();  // 描き直しても、語句の操作の段落・キーは選んだままにする
    $('emptyNote').hidden = state.loaded;
    $('tools').hidden = !state.loaded || state.view !== 'images';
    $('markTools').hidden = !state.loaded || state.view !== 'images';
    setDirty(state.dirty);
    updateSelectionInfo();
    paintResumeButton();
    paintTokenJumpButton();
}

// 行だけ描き直す（kind が変わったときの ⚠ の付け直し）
function rerenderRows() {
    commitEdit();
    $('gridBody').innerHTML = state.rows.map(rowHtml).join('');
    fitHints($('gridBody'));
}

function replaceRow(row) {
    state.byIndex.set(row.index, row);
    state.rows = state.rows.map(r => (r.index === row.index ? row : r));
    paintResumeButton();
    paintTokenJumpButton();
    paintMoveButton();  // マークや語句が変わって絞り込みから隠れた行は、実行N行の数から外す
    const tr = rowElement(row.index);
    if (!tr) return;
    tr.outerHTML = rowHtml(row);
    fitHints(rowElement(row.index));
}

async function refreshTable() {
    commitEdit();
    const body = await getJson('/get_table_data');
    state.sections = body.sections;
    state.rows = body.data;
    state.byIndex = new Map(body.data.map(r => [r.index, r]));
    state.tokenLimit = body.token_limit;
    state.draftSamples = body.draft_samples;
    state.draftExamples = body.draft_examples;
    state.draftPublic = body.draft_public;
    state.draftSparseLines = body.draft_sparse_lines;
    state.templates = body.templates;
    state.fixedSections = body.fixed_sections;
    state.autoKeys = body.auto_keys;
    state.othersSection = body.others_section;
    state.candidateGroups = body.candidate_groups;
    state.canDraft = body.can_draft;
    state.drafter = body.drafter || 'comfyui';
    $('draftBatch').hidden = !state.canDraft;  // 💯の右の、選んだ行に頼むボタンもqwen版・muse版だけ
    paintDraftBatch();
    state.viewChoices = body.view_choices;
    if (state.markChoices.one.length === 0) fillMarkFilters(body.mark_choices);
    state.markChoices = body.mark_choices;
    state.autoMarks = body.auto_marks;
    paintMarkFilters();
    // 全選択なら、読み直しても全行を選んだまま（増えた行も）
    state.selected = new Set(state.allSelected ? selectableIndexes() : [...state.selected].filter(i => state.byIndex.has(i)));
    if (!state.byIndex.has(state.anchor)) state.anchor = null;
    state.loaded = true;
    renderTable();
    refreshWords();
}

// ---- 英字だけ（キャプションや辞書に入る欄。全角は半角に、日本語などは消す） ----

// キャプションや辞書に入る欄（表の入力欄・語句の操作・単語のマークの語句・段落を追加・共用辞書の足す語句と改名）
const ENGLISH_FIELDS = 'td.cell textarea, #movePhrase, #moveNew, #autoMarkPhrase, #sectionName, #dictAddText, .rename-input, #groupName';
// 英字の記号にそろえる文字（全角の英数字・記号・空白は NFKD で半角になる）
const ENGLISH_MARKS = {'、': ',', '。': '.', '‘': "'", '’': "'", '“': '"', '”': '"', '–': '-', '—': '-', '\t': ' '};

// 英字にそろえ（全角は半角、アクセントは外す、「、」「。」と曲がった引用符・ダッシュは英字の記号、タブは空白）、
// そろえても英字（半角の英数字・記号・空白。複数行の欄は改行も）にならない文字は消す。{clean: 残した文字, removed: 消した文字}
function splitEnglish(text, multiline) {
    const allowed = multiline ? /[\x20-\x7e\n]/ : /[\x20-\x7e]/;
    const chars = [...text.normalize('NFKD').replace(/[̀-ͯ]/g, '')].map(ch => ENGLISH_MARKS[ch] ?? ch);
    return {clean: chars.filter(ch => allowed.test(ch)).join(''), removed: chars.filter(ch => !allowed.test(ch)).join('')};
}

const englishOnly = (text, multiline = true) => splitEnglish(text, multiline).clean;
const warnNotEnglish = removed => setStatus(`英字以外は入れられません（${removed} を外しました）`, 'warn');

// 欄の文字を英字だけにする（カーソルは、そろえたあとの同じ位置に）。消した文字があれば知らせる。変えたら true
function keepEnglish(el) {
    const multiline = el.tagName === 'TEXTAREA';
    const {clean, removed} = splitEnglish(el.value, multiline);
    if (clean === el.value) return false;
    const caret = englishOnly(el.value.slice(0, el.selectionStart), multiline).length;
    el.value = clean;
    el.setSelectionRange(caret, caret);
    if (removed) warnNotEnglish(removed);
    return true;
}

// ---- 空白と改行の印（打っている欄の上に、同じ文字組みの層を重ねて ␣ と ↵ だけを描く。文字には入らない） ----

// 欄から印の層へ写す文字組み（折り返しと文字の位置をそろえる）
const MIRRORED_STYLES = ['fontFamily', 'fontSize', 'fontWeight', 'fontStyle', 'letterSpacing', 'wordSpacing', 'lineHeight', 'tabSize',
    'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'borderTopWidth', 'borderRightWidth', 'borderBottomWidth', 'borderLeftWidth'];

const whitespaceHtml = text => escapeHtml(text)
    .replace(/ /g, '<span class="sp"> </span>')
    .replace(/\n/g, '<span class="nl"></span>\n');

// 印の層を描く（欄のすぐ後ろの要素）。欄の中がスクロールしていれば合わせる
function paintWhitespace(el) {
    const layer = el.nextElementSibling;
    layer.innerHTML = whitespaceHtml(el.value);
    layer.scrollTop = el.scrollTop;
    layer.scrollLeft = el.scrollLeft;
}

// 印の層の文字組みと幅を欄に合わせて描く。幅はスクロールバーを除いた欄の中身に合わせ、一行の欄は文字の上下の位置も合わせる
function fitWhitespace(el) {
    const layer = el.nextElementSibling;
    const style = getComputedStyle(el);
    MIRRORED_STYLES.forEach(name => { layer.style[name] = style[name]; });
    layer.style.width = `${el.clientWidth + parseFloat(style.borderLeftWidth) + parseFloat(style.borderRightWidth)}px`;
    if (el.tagName === 'INPUT') {
        layer.style.lineHeight = `${el.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom)}px`;
    }
    paintWhitespace(el);
}

// 欄を包んで印の層を重ねる（包んだ要素を返す。欄が画面にあれば、その場所で包む）
function withWhitespaceMarks(el) {
    const wrap = document.createElement(el.tagName === 'TEXTAREA' ? 'div' : 'span');
    wrap.className = 'ws';
    if (el.parentNode) el.replaceWith(wrap);
    const layer = document.createElement('div');
    layer.className = 'ws-marks';
    layer.setAttribute('aria-hidden', 'true');
    wrap.append(el, layer);
    el.addEventListener('focus', () => fitWhitespace(el));
    ['input', 'scroll', 'keyup', 'click', 'select'].forEach(type => el.addEventListener(type, () => paintWhitespace(el)));
    new ResizeObserver(() => fitWhitespace(el)).observe(el);  // 高さを合わせたとき・表示されたとき・窓の幅を変えたとき
    return wrap;
}

// ---- 入力欄 ----
// マウスを乗せた欄は入力欄になる（state.peek。フォーカスは移さず、行の選択も変えない。打たずに離れたら表示に戻す）。
// 入力欄にフォーカスが入ると、打っている欄（state.editor）になる（行を選び、フォーカスが外れたら確定する）。打っている間も、ほかの欄は乗せれば入力欄になる

// 欄の文字の部分（.text）を入力欄にする（フォーカスは移さない。copy allなどの行とpictureのボタンは残す）。表示中の欄と同じ形:
// 確定タグのある段落は、キーごとの欄に分ける（値のあるキーは名前の下、値の無いキーは名前の右。自動のキーの行もそのまま出す。最後に、ほかの行の「その他」）。
// 無い段落（action・else）は1つの欄。確定タグに extra のある段落（picture）は、extra に書けるので「その他」を出さない（前に書いたほかの行があれば、消えないように出す）
function openEditor(td) {
    const index = Number(td.closest('tr').dataset.index);
    const section = td.dataset.section;
    const row = state.byIndex.get(index);
    const keys = editKeys(section);
    const {values, rest} = splitText(row.texts[section] || '', keys);
    const others = !keys.includes('extra') || rest.length > 0;
    const fieldOf = (key, value) => {
        const el = document.createElement('textarea');
        el.dataset.key = key;
        el.value = value;
        el.rows = 1;  // 1行から（打った分だけ伸びる）
        return el;
    };
    const fields = [...keys.map(key => fieldOf(key, values[key])), ...(others ? [fieldOf('', rest.join('\n'))] : [])];
    const byKey = new Map(fields.map(el => [el.dataset.key, el]));
    const labeled = (el, name) => {
        const box = document.createElement('div');
        box.className = el.value ? 'field' : 'field inline';
        const label = document.createElement('div');
        label.className = 'field-key';
        label.textContent = `${name}:`;
        box.append(label, withWhitespaceMarks(el));
        return box;
    };
    const autoLine = key => {
        const box = document.createElement('div');
        box.innerHTML = autoLineHtml(key, row);
        return box.firstElementChild;
    };
    const editor = document.createElement('div');
    editor.className = keys.length ? 'editor split' : 'editor';
    editor.append(...(keys.length
        ? [...templateKeys(section).map(key => (byKey.has(key) ? labeled(byKey.get(key), key) : autoLine(key))),
            ...(others ? [labeled(byKey.get(''), 'その他')] : [])]
        : [withWhitespaceMarks(fields[0])]));
    td.querySelector('.text').replaceChildren(editor);
    const opened = {index, section, td, keys, fields, root: editor};
    fields.forEach(el => {
        el.addEventListener('input', () => { autosize(el); showSuggestions(el, section, editorContext); });
        el.addEventListener('keydown', event => {
            if (handleSuggestKey(event)) return;
            if (event.key === 'Escape' || (event.key === 'Enter' && event.ctrlKey)) {
                event.preventDefault();
                commitEdit();
            }
        });
        el.addEventListener('keyup', event => {
            if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) showSuggestions(el, section, editorContext);
        });
        el.addEventListener('click', () => {
            showSuggestions(el, section, editorContext);
            // 選んだ範囲の中をクリックすると、範囲はクリックの後で外れる。外れたら、カーソルの位置で候補を出し直す（語の終わりなら後ろに足す）
            if (el.selectionStart !== el.selectionEnd) {
                setTimeout(() => {
                    if (el.selectionStart === el.selectionEnd && document.activeElement === el) {
                        showSuggestions(el, section, appendAtCaret(editorContext));
                    }
                }, 0);
            }
        });
    });
    autosizeAll(fields);
    // フォーカスが入ったら、打っている欄にする
    editor.addEventListener('focusin', () => activate(opened));
    // 欄を移っても確定しない（前の欄の候補はしまう）。欄の外へフォーカスが出たら確定する
    editor.addEventListener('focusout', event => {
        hideSuggestions();
        if (state.editor === opened && !editor.contains(event.relatedTarget)) commitEdit();
    });
    // キーの名前などを押してもフォーカスを外さない（外すと確定する）。キーの名前を押せば、その欄へ
    editor.addEventListener('mousedown', event => {
        if (event.target.tagName === 'TEXTAREA') return;
        event.preventDefault();
        const label = event.target.closest('.field-key');
        if (label) focusEnd(label.nextElementSibling.querySelector('textarea'));
    });
    return opened;
}

// マウスを乗せた欄を入力欄にする（打っている欄は、そのまま）。前に乗せていた欄は表示に戻す。tdがnullなら戻すだけ
function peekCell(td) {
    if (state.peek && !state.peek.root.isConnected) state.peek = null;  // 行や表を描き直すと消える
    if (td && td === state.peek?.td) return;
    closePeek();
    if (td && td !== state.editor?.td) state.peek = openEditor(td);
}

// 乗せて開いていた欄を表示に戻す（フォーカスが入っていないので、書き換えは無い）
function closePeek() {
    const peek = state.peek;
    if (!peek) return;
    state.peek = null;
    if (peek.root.isConnected) peek.td.innerHTML = cellHtml(peek.section, state.byIndex.get(peek.index));
}

// 欄を描き直す（打っている欄は触らない。乗せて開いていた欄は、新しい中身で開き直す）
function repaintCell(td, section, row) {
    if (td === state.editor?.td) return;
    const peeked = td === state.peek?.td;
    if (peeked) state.peek = null;
    td.innerHTML = cellHtml(section, row);
    if (peeked) state.peek = openEditor(td);
}

// 欄の編集を始める（入力欄の外を押したとき・畳んだ列を開いたとき）: 最初の値の無いキーの欄（無ければ最後の欄）の末尾から
function startEdit(td) {
    if (td === state.editor?.td) return;
    commitEdit();
    peekCell(td);
    const {fields} = state.peek;
    focusEnd(fields.find(el => el.dataset.key && !el.value.trim()) || fields[fields.length - 1]);
}

// 入力欄にフォーカスが入った: 打っている欄にする（前に打っていた欄は確定する）。その行を選ぶ（選択中の行の中なら選択はそのまま）
function activate(opened) {
    if (state.editor === opened) return;
    commitEdit();
    if (state.peek === opened) state.peek = null;
    state.editor = opened;
    if (!state.selected.has(opened.index)) {
        state.selected = new Set([opened.index]);
        state.allSelected = false;
        state.anchor = opened.index;
        paintSelection();
    }
}

function focusEnd(el) {
    el.focus();
    el.setSelectionRange(el.value.length, el.value.length);
}

function commitEdit() {
    const editor = state.editor;
    if (!editor) return;
    state.editor = null;
    hideSuggestions();
    const row = state.byIndex.get(editor.index);
    const fields = editor.fields.map(el => spacesToCommasInField({key: el.dataset.key, value: el.value}));
    const text = tidyInput(composeEditor(fields, editor.keys), editor.section);
    const changed = text !== (row.texts[editor.section] || '');
    row.texts[editor.section] = text;
    editor.td.innerHTML = cellHtml(editor.section, row);
    if (!changed) return;
    refreshAutoMarks(row);
    track(sendText(row, editor.section, text)).catch(e => setStatus(String(e.message || e), 'error'));
}

// 入力が変わった行の単語のマークを付け直す（単語のマークの絞り込みにも合わせる。隠れた行は、実行N行の数から外す）
function refreshAutoMarks(row) {
    paintMoveButton();
    const tr = rowElement(row.index);
    if (!tr) return;
    tr.querySelector('td.marks').outerHTML = marksHtml(row);
    tr.classList.toggle('filtered', !matchesFilter(row));
}

async function sendText(row, section, text) {
    const res = await postJson('/update_text', {row_index: row.index, section, text});
    if (!res.success) {
        setStatus(`${row['サムネイル']} の入力を反映できませんでした`, 'error');
        return;
    }
    row.caption = res.caption;
    row.tokens = res.tokens;
    row.characters = res.characters;
    row.edited_at = res.edited_at;
    paintResumeButton();
    paintTokenJumpButton();
    const tr = rowElement(row.index);
    if (tr) {
        tr.querySelector('td.thumb .tokens').outerHTML = tokensHtml(row);
        // preview を出していれば（右端の列を開いていれば）、書き出す文面も描き直す
        if (!state.sideFolded && sideView() === 'preview') {
            tr.querySelector('td.hint').outerHTML = previewHtml(row);
            fitHints(tr);
        }
        // 人物の段落を書き換えると characters が変わるので picture の欄を描き直す（打っている欄なら触らない）
        const picture = tr.querySelector('td.cell[data-section="picture"]');
        if (picture && !picture.classList.contains('folded')) repaintCell(picture, 'picture', row);
    }
    paintDraftButtons();  // キャプションが空になった・空でなくなったら、下の行の見本の数が変わる
    setDirty(true);
    refreshWords();
}

// view のボタン: 押した行（選択中の行の中なら選択中の全行）の view の行に、組の語句を1つだけ置く
async function choose(button) {
    const index = Number(button.closest('tr').dataset.index);
    const rows = state.selected.has(index) ? visibleIndexes().filter(i => state.selected.has(i)) : [index];
    const group = choiceGroup(button.dataset.group);
    const clear = button.classList.contains('clear');
    commitEdit();
    await settled();
    const res = await postJson('/set_choice', {
        rows, section: 'picture', key: 'view', group,
        phrase: clear ? group[0] : button.dataset.phrase,
        on: !clear && !button.classList.contains('on'),
    });
    if (!res.success) return setStatus(res.message || '選べませんでした', 'error');
    res.rows.forEach(replaceRow);
    setDirty(true);
    refreshWords();
}

// ---- copy all・paste if formatted・del area（確定タグのある段落の欄の先頭の行） ----

// 押したボタンの行と段落。書いている欄があれば、先に確定する
function clipTarget(button) {
    const td = button.closest('td.cell');
    const row = state.byIndex.get(Number(td.closest('tr').dataset.index));
    commitEdit();
    return {row, section: td.dataset.section};
}

// OS のクリップボード。使えないとき（読む許可が無いときなど）は、わけを添えて投げる
async function useClipboard(action) {
    try {
        return await action(navigator.clipboard);
    } catch (e) {
        throw new Error(`クリップボードを使えませんでした（ブラウザの許可を確かめてください）: ${e.message || e}`);
    }
}

// copy all: 欄の入力を全部（キーの無い文も）、クリップボードへ。空の欄はコピーしない（クリップボードはそのまま）
async function copyAll(button) {
    const {row, section} = clipTarget(button);
    const text = row.texts[section] || '';
    if (!text.trim()) return setStatus(`${row['サムネイル']}の${section}に入力が無いので、コピーしませんでした`, 'warn');
    await useClipboard(clipboard => clipboard.writeText(text));
    setStatus(`${row['サムネイル']}の${section}をコピーしました`, 'ok');
}

// 貼る形に読む: 空でない行がすべて「キー: 語句」なら（頭の空白と「- 」は外して読む。下書きの答えの形も）、
// 自動のキー（characters）を除いて「キー: 語句」に直した行。キーの無い行があるとき・空のときは null
function formattedLines(text) {
    const parsed = text.split(/\r?\n/).filter(line => line.trim()).map(parseLine);
    if (!parsed.length || parsed.some(p => !p.key)) return null;
    return parsed.filter(p => !state.autoKeys.includes(p.key)).map(p => renderInputLine(p.key, p.phrases));
}

// paste if formatted: クリップボードが貼る形なら、欄の入力を置き換える（入力欄で確定したときと同じく、確定タグのキーは並びどおりに
// 1行ずつ、ほかのキーは後ろ。語句の無い行（段落の名前だけの girl: など）は落とす）
async function pasteFormatted(button) {
    const {row, section} = clipTarget(button);
    const lines = formattedLines(await useClipboard(clipboard => clipboard.readText()));
    if (!lines) return setStatus('形式が合わないので貼りませんでした（全部の行が「キー: 語句」のときだけ貼ります）', 'warn');
    const text = tidyInput(composeEditor([{key: '', value: lines.join('\n')}], editKeys(section)), section);
    if (!text) return setStatus('貼る語句が無いので貼りませんでした', 'warn');
    await settled();  // 書いていた分を送り終えてから、置き換えを送る
    const changed = text !== (row.texts[section] || '');
    row.texts[section] = text;
    const td = rowElement(row.index)?.querySelector(`td.cell[data-section="${CSS.escape(section)}"]`);
    if (td) repaintCell(td, section, row);
    setStatus(`${row['サムネイル']}の${section}に貼りました`, 'ok');
    if (!changed) return;
    refreshAutoMarks(row);
    await track(sendText(row, section, text));
}

// del area（paste if formattedの右。0.7秒長押し。表の押下から）: 欄の入力を全部（「その他」の行も）消す。書いている欄があれば
// 先に確定する（その欄なら、書いた分も消える）。空の欄は消さない。行と段落は押したときのもの（長押しの間に欄を描き直しても同じ欄）
async function deleteArea(index, section) {
    commitEdit();
    const row = state.byIndex.get(index);
    if (!(row.texts[section] || '').trim()) return setStatus(`${row['サムネイル']}の${section}に入力が無いので、消しませんでした`, 'warn');
    await settled();  // 書いていた分を送り終えてから、消すのを送る
    row.texts[section] = '';
    const td = rowElement(row.index)?.querySelector(`td.cell[data-section="${CSS.escape(section)}"]`);
    if (td) repaintCell(td, section, row);
    setStatus(`${row['サムネイル']}の${section}を消しました`, 'ok');
    refreshAutoMarks(row);
    await track(sendText(row, section, ''));
}

// ---- 行の選択（クリック: その行だけ / Ctrl: 足し引き / Shift: 最後にクリックした行からの範囲） ----

function visibleIndexes() {
    const showDead = $('showDead').checked;
    return state.rows.filter(r => (showDead || !r.is_dead) && matchesFilter(r)).map(r => r.index);
}

function selectVisible() {
    state.selected = new Set(visibleIndexes());
    state.allSelected = false;
    paintSelection();
}

// 全選択で選ぶ行: 絞り込みに関わらず全行（削除済みの行は、削除済みを見せているときだけ）
function selectableIndexes() {
    const showDead = $('showDead').checked;
    return state.rows.filter(r => showDead || !r.is_dead).map(r => r.index);
}

// 全選択（3段目の帯の「表示中を選択」の右）: 全行を選び、行の選び方を変えるまで押された見た目にする
function selectAll() {
    state.selected = new Set(selectableIndexes());
    state.allSelected = true;
    paintSelection();
}

// 見えなくなった行を選択から外す
function dropHiddenFromSelection() {
    const visible = new Set(visibleIndexes());
    state.selected = new Set([...state.selected].filter(i => visible.has(i)));
    paintSelection();
}

function selectRow(index, event) {
    const additive = event.ctrlKey || event.metaKey;
    state.allSelected = false;
    if (event.shiftKey && state.anchor !== null) {
        const order = visibleIndexes();
        const from = order.indexOf(state.anchor);
        const to = order.indexOf(index);
        const range = from < 0 || to < 0 ? [index] : order.slice(Math.min(from, to), Math.max(from, to) + 1);
        state.selected = new Set(additive ? [...state.selected, ...range] : range);
    } else if (additive) {
        if (state.selected.has(index)) state.selected.delete(index);
        else state.selected.add(index);
        state.anchor = index;
    } else {
        const onlyThis = state.selected.size === 1 && state.selected.has(index);
        state.selected = new Set(onlyThis ? [] : [index]);
        state.anchor = index;
    }
    paintSelection();
}

function paintSelection() {
    // 全選択は、選べる行がすべて選ばれている間だけ（削除済みを見せたなどで欠けたら外す）
    state.allSelected &&= selectableIndexes().every(i => state.selected.has(i));
    for (const tr of $('gridBody').rows) tr.classList.toggle('selected', state.selected.has(Number(tr.dataset.index)));
    updateSelectionInfo();
}

function updateSelectionInfo() {
    paintMoveButton();  // 選んだ行の数は、語句の操作の実行のボタンに出す（実行N行）
    $('selectAllButton').classList.toggle('on', state.allSelected);
    $('selectAllButton').setAttribute('aria-pressed', String(state.allSelected));
    $('deselectButton').hidden = state.selected.size === 0;  // 行を選んでいる間だけ、選択解除を出す
    $('deleteImagesButton').disabled = state.selected.size === 0;  // 画像削除は場所を取ったまま、押せなくする（帯がずれない）
    paintDraftBatch();
}

// ---- 操作 ----

// actionのキーなしの文を、入力欄で確定したときと同じく「.」で終える（. ! ?で終わらなければ「.」を足す。帯の候補は「.」を外して出すため）
function endedSentence(text) {
    const ended = endSentence(text);
    return /[.!?]$/.test(ended) ? ended : `${ended}.`;
}

// 語句の操作の追加・削除: 選んだ行（rows）の段落のキーに、語句を足す・消す（消す語句の無い行は何もしない）。actionのキーなしの文は、
// 「.」で終えて送る（endedSentence）
async function bulkEdit(op, rows) {
    const phrases = $('movePhrase').value.trim();
    const [key, section] = [$('moveFrom').value, $('moveSection').value];
    if (!phrases) return setStatus('語句を入力してください', 'error');
    const text = key ? `${key}: ${spacesToCommas(phrases)}` : section === 'action' ? endedSentence(phrases) : phrases;
    const res = await postJson(op === 'add' ? '/add_phrase' : '/remove_phrase', {rows, section, text});
    if (!res.success) return setStatus(res.message || `${op === 'add' ? '追加' : '削除'}できませんでした`, 'error');
    res.rows.forEach(replaceRow);
    $('movePhrase').value = '';
    paintWhitespace($('movePhrase'));
    hideSuggestions();
    setDirty(true);
    refreshWords();
    const done = `${rows.length}行${op === 'add' ? 'に追加' : 'から削除'}しました`;
    if (res.skipped) return setStatus(`${done}（${res.skipped}行は、排他制限のkindの別の語句があるので足していません）`, 'warn');
    setStatus(done, 'ok');
}

async function addSection() {
    const name = $('sectionName').value.trim();
    if (!name) return;
    $('sectionName').value = '';  // 応答を待つ間に次の名前を打っても消さないよう、送った時点で空にする
    const res = await postJson('/add_section', {name});
    if (!res.success) {
        if (!$('sectionName').value) $('sectionName').value = name;
        return setStatus(res.message, 'error');
    }
    setDirty(true);
    await refreshTable();
}

async function renameSection(old) {
    const typed = window.prompt('新しい段落名', old);
    if (typed === null) return;
    const {clean: name, removed} = splitEnglish(typed, false);  // 段落の名前もキャプションに出るので英字だけ
    if (removed) warnNotEnglish(removed);
    if (!name.trim() || name.trim() === old) return;
    await settled();
    const res = await postJson('/rename_section', {old, new: name});
    if (!res.success) return setStatus(res.message, 'error');
    setDirty(true);
    await refreshTable();
}

async function removeSection(name) {
    const message = `段落「${name}」を表から外しますか？\nこの段落の入力も消えます（保存しなければ、プロジェクトを開き直すと戻ります）。`;
    if (!window.confirm(message)) return;
    await settled();
    const res = await postJson('/remove_section', {name});
    if (!res.success) return setStatus(res.message, 'error');
    setDirty(true);
    await refreshTable();
}

async function freezeDictionary() {
    if (!window.confirm('今使っている語句と単語を共用辞書に入れますか？\n入れた語句は、どの画像からも消えても候補に残ります。')) return;
    commitEdit();
    await settled();
    const res = await postJson('/freeze');
    if (!res.success) return setStatus(res.message, 'error');
    refreshWords();
    setStatus(res.message, 'ok');
}

async function refreshProjects() {
    const body = await getJson('/get_existing_projects');
    const options = body.projects
        .sort((a, b) => a.name.localeCompare(b.name))
        .map(p => `<option value="${escapeHtml(p.name)}" title="${escapeHtml(p.image_path)}">${escapeHtml(p.name)}</option>`);
    $('projectSelect').innerHTML = ['<option value="">選んでください</option>', ...options].join('');
    $('projectSelect').value = state.projectName;
}

const confirmDiscard = () => !state.dirty || window.confirm('保存していない変更があります。破棄して続けますか？');

// 読み込み（保存の読み直しも）で、拡張子だけ違う画像の名前を変えたこと（と、変えられなかった画像）
const renamedNote = ({renamed = [], rename_failed: failed = []} = {}) =>
    (renamed.length ? `。拡張子だけ違う画像の名前を変えて保存しました: ${renamed.map(([from, to]) => `${from} → ${to}`).join('、')}` : '')
    + (failed.length ? `。名前を変えられませんでした: ${failed.join('、')}` : '');

// report: 読み込みの応答（名前を変えた画像）
async function opened(name, report = {}) {
    state.projectName = name;
    state.foldedSections = loadFolded('sections');
    state.sideView = loadSideView();
    state.sideFolded = loadSideFolded();
    state.thumbZoomed = loadThumbZoom();
    state.selected = new Set();
    state.allSelected = false;
    state.anchor = null;
    state.dirty = false;
    await refreshTable();
    await refreshProjects();
    const note = renamedNote(report);
    setStatus(`「${name}」を開きました（${state.rows.length} 枚）${note}`, note ? 'warn' : 'ok');
}

async function openProject() {
    const name = $('projectSelect').value;
    if (!name) return;
    commitEdit();
    if (!confirmDiscard()) {
        $('projectSelect').value = state.projectName;
        return;
    }
    await settled();
    const res = await postJson('/load_existing_project', {project_name: name});
    if (!res.success) {
        $('projectSelect').value = state.projectName;
        return setStatus(res.message, 'error');
    }
    $('imageDir').value = res.image_dir;
    await opened(name, res);
}

// confirmed: 未保存の変更を破棄してよいか、もう確かめた（参照…から）
async function loadDirectory(confirmed = false) {
    const dir = $('imageDir').value.trim();
    if (!dir) return setStatus('画像フォルダのパスを入力してください', 'error');
    commitEdit();
    if (!confirmed && !confirmDiscard()) return;
    await settled();
    const res = await postJson('/load_directory', {image_dir: dir});
    if (!res.success) return setStatus(res.message, 'error');
    await opened(dir.replace(/["']/g, '').replace(/[\\/]+$/, '').split(/[\\/]/).pop(), res);
}

// 参照…: このPCでフォルダを選ぶ窓をアプリ側で開き、選んだらそのまま読み込む
async function browseDirectory() {
    commitEdit();
    if (!confirmDiscard()) return;
    $('browseButton').disabled = true;
    setStatus('フォルダを選ぶ窓を開きました（見当たらなければタスクバーを見てください）');
    try {
        const res = await postJson('/choose_directory', {initial: $('imageDir').value.trim()});
        if (!res.success) return setStatus(res.message, 'error');
        if (!res.path) return setStatus('フォルダの選択をやめました');
        $('imageDir').value = res.path;
        await loadDirectory(true);
    } finally {
        $('browseButton').disabled = false;
    }
}

// 改名…: 今の名前を入れた窓を開く。下書きを頼んでいる間と、保存していない変更があるときは止める
function openRenameDialog() {
    commitEdit();
    if (state.draftBusy.size) return setStatus(`${drafterName()}が書き終わってから改名してください`, 'error');
    if (state.dirty) return setStatus('保存してから改名してください', 'error');
    $('renameName').value = state.projectName;
    $('renameDialog').returnValue = '';
    $('renameDialog').showModal();
    $('renameName').select();
}

// プロジェクトの名前（画像フォルダ・data_out・data_work のフォルダ名）を変えて開き直す。ブラウザに覚えたものも新しい名前へ移す
async function renameProject() {
    const from = state.projectName;
    await settled();
    const res = await postJson('/rename_project', {name: $('renameName').value});
    if (!res.success) return setStatus(res.message, 'error');
    moveRemembered(from, res.project_name);
    $('imageDir').value = res.image_dir;
    await opened(res.project_name, res);
    const note = renamedNote(res);
    setStatus(`「${from}」を「${res.project_name}」に改名しました${note}`, note ? 'warn' : 'ok');
}

async function save() {
    if (!state.loaded) return;
    commitEdit();
    await settled();
    const res = await postJson('/save_data');
    if (!res.success) return setStatus(res.message, 'error');
    state.dirty = false;
    await refreshTable();
    await refreshProjects();
    const note = renamedNote(res);
    setStatus(`保存しました${note}`, note ? 'warn' : 'ok');
}

async function removeDead() {
    if (!window.confirm('削除済み画像の行を完全に削除しますか？（あわせて保存します）')) return;
    commitEdit();
    await settled();
    const res = await postJson('/remove_all_dead');
    if (!res.success) return setStatus(res.message, 'error');
    state.dirty = false;
    await refreshTable();
    setStatus(res.message, 'ok');
}

// 画像削除（2段目の左端。0.7秒長押し）: 選んだ行の画像をごみ箱へ移し、その行を削除済みにする（入力は残る）。
// 削除済みにした行は選択から外す。下書きを頼んでいる間は止める
async function deleteImages() {
    if (!state.selected.size) return;
    if (state.draftBusy.size) return setStatus(`${drafterName()}が書き終わってから削除してください`, 'error');
    commitEdit();
    await settled();
    const res = await postJson('/delete_images', {names: [...state.selected].map(i => state.byIndex.get(i)['サムネイル'])});
    if (!res.success) return setStatus(res.message, 'error');
    const deleted = new Set(res.deleted);
    state.selected = new Set([...state.selected].filter(i => !deleted.has(state.byIndex.get(i)['サムネイル'])));
    await refreshTable();
    setStatus(res.message, res.failed.length ? 'warn' : 'ok');
}

function toggleDead() {
    $('grid').classList.toggle('hide-dead', !$('showDead').checked);
    dropHiddenFromSelection();
    paintTokenJumpButton();
}

// ---- マーキング ----

// マークの記号の並び（A〜Lのように最初と最後）。クリアのボタンと知らせに使う
const markRange = labels => `${labels[0]}〜${labels[labels.length - 1]}`;

// クリアのボタンの名前（記号は marks.py の表から）
function fillMarkFilters(choices) {
    document.querySelectorAll('.clear-marks .hold').forEach(button => {
        const range = markRange(button.dataset.column === 'mark' ? choices.one : choices.many);
        button.textContent = `${range} をクリア`;
        button.title = `0.7秒長押しで、全行の ${range} を消す`;
    });
}

// 絞り込みのボタン（3段目の帯）を描く: 段（排他・複数・単語）ごとに2段。上の段は名前・左端の ☓（その段の印の無い行）・記号、
// 下の段は記号の真下に ☓（その印の無い行）。押しているものはon。単語の①〜㉔は設定の無いもの（と下の ☓）を薄く、語句はtitle（右クリックで設定）
function paintMarkFilters() {
    const noneTitle = {one: '排他の印の無い行だけ', many: '複数の印の無い行だけ', auto: '単語の印の無い行だけ'};
    document.querySelectorAll('#markFilters .filter-group').forEach(group => {
        const kind = group.dataset.kind;
        const button = (pressed, mark, label, title, extra = '') => `<button type="button" class="filter-btn${extra}` +
            `${pressed.has(mark) ? ' on' : ''}" data-kind="${kind}" data-mark="${mark}" title="${escapeHtml(title)}">${escapeHtml(label)}</button>`;
        const unset = i => (kind === 'auto' && !state.autoMarks[i] ? ' unset' : '');
        const pairs = state.markChoices[kind].map((label, i) => (kind === 'auto'
            ? button(state.filter[kind], i, label, autoMarkTitle(i), ` auto-mark${unset(i)}`)
            : button(state.filter[kind], i, label, `${label} の行だけ（もう一度押すと外す）`))
            + button(state.without[kind], i, '☓', `${label} の無い行だけ（もう一度押すと外す）`, ` without${unset(i)}`));
        group.innerHTML = `<span class="filter-label">${escapeHtml(group.dataset.label)}</span>` +
            button(state.without[kind], 'none', '☓', `${noneTitle[kind]}（もう一度押すと外す）`, ' none') + '<span></span>' + pairs.join('');
    });
}

// 絞り込みのボタンを押す・外す（印のボタンは押したもののどれかがある行、☓ はどれも無い行を出す）
function toggleFilter(kind, mark, without) {
    const pressed = (without ? state.without : state.filter)[kind];
    if (pressed.has(mark)) pressed.delete(mark);
    else pressed.add(mark);
    paintMarkFilters();
    applyFilter();
}

// ---- 単語のマークの設定（帯の①〜㉔を右クリック: 段落 → キー → 語句を選ぶと、その語句のある行に付く。段落の末尾はany） ----

// キーの選択肢を、選んでいる段落に合わせる（anyはキーを見ないので、選べない「（どのキーも・文も）」だけ）
function fillAutoMarkKeys(prefer) {
    const section = $('autoMarkSection').value;
    const any = section === ANY_SECTION;
    fillOptions($('autoMarkKey'), any ? [''] : wordMarkKeys(section), any ? '' : prefer, any ? () => ANY_KEY_LABEL : keyLabel);
    $('autoMarkKey').disabled = any;
}

// 設定の欄を、押したボタンの下に開く（今の設定を入れておく）
function openAutoMarkForm(button) {
    const i = Number(button.dataset.mark);
    const m = state.autoMarks[i];
    const form = $('autoMarkForm');
    form.dataset.mark = i;
    $('autoMarkLabel').textContent = state.markChoices.auto[i];
    fillOptions($('autoMarkSection'), [...baseSections(), ANY_SECTION], m ? m.section : null);
    fillAutoMarkKeys(m ? m.key : null);
    $('autoMarkPhrase').value = m ? m.phrase : '';
    paintWhitespace($('autoMarkPhrase'));
    form.hidden = false;
    const rect = button.getBoundingClientRect();
    form.style.left = `${Math.max(0, Math.min(rect.left, window.innerWidth - form.offsetWidth - 8))}px`;
    form.style.top = `${rect.bottom + 2}px`;
    $('autoMarkPhrase').focus();
}

function closeAutoMarkForm() {
    $('autoMarkForm').hidden = true;
    hideSuggestions();
}

// 設定を送る（mark が null なら外す）。行の単語のマークと絞り込みを描き直す（保存はまだ）
async function sendAutoMark(mark) {
    const res = await postJson('/set_auto_mark', {index: Number($('autoMarkForm').dataset.mark), mark});
    if (!res.success) return setStatus(res.message, 'error');
    state.autoMarks = res.auto_marks;
    state.autoMarks.forEach((m, i) => {  // 外した番号の絞り込み（下の ☓ も）も外す
        if (m) return;
        state.filter.auto.delete(i);
        state.without.auto.delete(i);
    });
    closeAutoMarkForm();
    paintMarkFilters();
    rerenderRows();
    applyFilter();
    setDirty(true);
}

const saveAutoMark = () => sendAutoMark({section: $('autoMarkSection').value, key: $('autoMarkKey').value,
    phrase: splitPhrases($('autoMarkPhrase').value)[0] || ''});

function applyFilter() {
    for (const tr of $('gridBody').rows) {
        tr.classList.toggle('filtered', !matchesFilter(state.byIndex.get(Number(tr.dataset.index))));
    }
    dropHiddenFromSelection();
    paintTokenJumpButton();
}

// 対象の行: 押した行が選択中なら選択中の（見えている）全行、そうでなければその行だけ
function targetRows(index) {
    return state.selected.has(index) ? visibleIndexes().filter(i => state.selected.has(i)) : [index];
}

async function sendMarks(url, payload) {
    commitEdit();
    await settled();
    const res = await postJson(url, payload);
    if (!res.success) return setStatus(res.message || 'マークを付けられませんでした', 'error');
    res.rows.forEach(replaceRow);
    setDirty(true);
}

// 排他のマーク（番号）: 対象の行がみなそのマークなら外し、そうでなければ付ける
function markOne(rows, mark) {
    const all = rows.every(i => state.byIndex.get(i).mark === mark);
    return sendMarks('/set_mark', {rows, mark: all ? null : mark});
}

// 複数のマーク（番号）: 対象の行がみなその番号を持っていれば外し、そうでなければ付ける
function markMany(rows, mark) {
    const all = rows.every(i => state.byIndex.get(i).marks.includes(mark));
    return sendMarks('/set_marks', {rows, mark, on: !all});
}

function clickMark(button) {
    const rows = targetRows(Number(button.closest('tr').dataset.index));
    const mark = Number(button.dataset.mark);
    return button.dataset.kind === 'one' ? markOne(rows, mark) : markMany(rows, mark);
}

// 行の①〜㉔: その番号の語句を行に入れる（選択中の行の中で押すと選択中の全行）。* を含む語句は、合う語句のうち件数が最も多いもの
// （サーバーが決める）。付いている行と、排他制限の kind の別の語句がある行には入れない（付いている行だけなら何もしない）
async function putWordMark(span) {
    const i = Number(span.dataset.mark);
    const label = state.markChoices.auto[i];
    if (!state.autoMarks[i]) return setStatus(`${label} は語句が決まっていません（帯の ${label} を右クリックで決めます）`, 'warn');
    const rows = targetRows(Number(span.closest('tr').dataset.index));
    if (rows.every(r => autoMarksOf(state.byIndex.get(r)).includes(i))) return;
    commitEdit();
    await settled();
    const res = await postJson('/add_word_mark', {rows, index: i});
    if (!res.success) return setStatus(res.message, 'error');
    res.rows.forEach(replaceRow);
    const put = rows.length - res.skipped;
    if (!put) return setStatus(`${label}: 入れられる行がありませんでした（付いているか、排他制限の kind の別の語句があります）`, 'warn');
    setDirty(true);
    refreshWords();
    const done = `${put} 行に「${res.phrase}」を入れました`;
    setStatus(res.skipped ? `${done}（${res.skipped} 行は、付いているか排他制限の kind の別の語句があるので入れていません）` : done,
        res.skipped ? 'warn' : 'ok');
}

// キーボード（入力欄の外で）: Ctrl+A で表示中をすべて選択（マークのショートカットは無い。マークが増えて数字キーでは足りない）
function handleMarkKey(event) {
    const typing = event.target instanceof Element && event.target.closest('input, textarea, select');
    if (typing || !state.loaded || state.view !== 'images') return;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'a') {
        event.preventDefault();
        selectVisible();
    }
}

// 長押し（0.7秒）でマークの列を全行クリア。短く押しただけなら案内だけ出す
const HOLD_MS = 700;  // 長押しで実行するまでの時間（ボタンの中の帯もこの時間で満タンになる）

// 長押しの1回（0.7秒でrunを行う）。押している間はボタンの中で帯が伸び、満タンで実行。短く押しただけならhintを出すだけ
function holdPress(button, run, hint) {
    const ends = ['pointerup', 'pointerleave', 'pointercancel'];
    button.style.setProperty('--hold-ms', `${HOLD_MS}ms`);
    button.classList.add('holding');
    let timer = setTimeout(() => {
        timer = null;
        button.classList.remove('holding');
        guarded(run)();
    }, HOLD_MS);
    const cancel = () => {
        ends.forEach(name => button.removeEventListener(name, cancel));
        if (timer === null) return;
        clearTimeout(timer);
        timer = null;
        button.classList.remove('holding');
        setStatus(hint);
    };
    ends.forEach(name => button.addEventListener(name, cancel));
}

// 長押し（0.7秒）でrunを行うボタンにする（描き直すボタン（行の←apply）は、表の押下からholdPressへ渡す）
function holdToRun(button, run, hint) {
    button.addEventListener('pointerdown', () => holdPress(button, run, hint));
}

async function clearMarks(column) {
    const res = await postJson('/clear_marks', {column});
    if (!res.success) return setStatus(res.message, 'error');
    setDirty(true);
    await refreshTable();
    setStatus(`全行の ${markRange(state.markChoices[column === 'mark' ? 'one' : 'many'])} を消しました`, 'ok');
}

async function deselectAll() {
    state.selected = new Set();
    state.allSelected = false;
    state.anchor = null;
    paintSelection();
    setStatus('選択を解除しました', 'ok');
}

// 語句の操作の追加・削除のキー（共用辞書の画面の足す欄も）: 段落の確定タグ、辞書でその段落に使われたキー、（キーなし）
function bulkKeys(section) {
    const template = editKeys(section);
    const used = [...new Set(state.phrases.filter(p => p.section === section && p.key).map(p => p.key))];
    const keys = [...template, ...used.filter(k => !template.includes(k))];
    return template.length ? [...keys, ''] : ['', ...keys];
}

// 語句の操作の追加・削除の語句の欄の文脈: キーは選んだもの。キーなしなら文と単語（bare: actionの文は、文末の「.」を外して出す）
// 入力欄と同じく、選んだ範囲は無いものとして見る
function bulkContext(el) {
    const key = $('moveFrom').value;
    const caret = el.selectionStart;
    const end = el.selectionEnd;
    const value = el.value.slice(0, caret) + el.value.slice(end);
    const before = value.slice(0, caret);
    const after = value.slice(caret);
    const current = key ? splitPhrases(spacesToCommas(value)) : [];
    const base = {end, after, current, cellPhrases: key ? {[key]: current} : {}, bare: true};
    if (key) {
        const segment = before.lastIndexOf(',') + 1;
        return {...base, mode: 'phrase', key, ...phraseQuery(before.slice(segment), segment)};
    }
    const lastBreak = Math.max(before.lastIndexOf(' '), before.lastIndexOf(','));
    if (lastBreak >= 0) {
        const lead = before.length - before.trimStart().length;
        return {...base, mode: 'word', key: null, query: before.slice(lastBreak + 1), queryStart: lastBreak + 1, spaces: spacesAfterWord(before),
            ...sentenceQuery(before.slice(lead), lead)};
    }
    const query = before.trimStart();
    const queryStart = before.length - query.length;
    return {...base, mode: 'keyless', key: null, query, queryStart, typed: query, sentenceStart: queryStart};
}

// ---- 段落（A, Bを除いた名前）・キー・語句を選ぶ欄（語句の操作の移す・置換・単語のマークの設定） ----

// 選択肢を入れ直す（prefer か、前に選んでいたものが新しい選択肢にもあれば残す）
function fillOptions(select, list, prefer = null, label = v => v) {
    const keep = prefer ?? select.value;
    select.innerHTML = list.map(v => `<option value="${escapeHtml(v)}">${escapeHtml(label(v))}</option>`).join('');
    if (list.includes(keep)) select.value = keep;
}

// 単語のマークのキーの選択肢: 段落のキーと「（キーなし）」（文に合わせる）。確定タグの無い段落（action など）はキーなしが先
function wordMarkKeys(section) {
    const keys = sectionKeys(section);
    return editKeys(section).length ? [...keys, ''] : ['', ...keys];
}

// 段落の選択肢: A, B を除いた名前（表の並び）
const baseSections = () => [...new Set(state.sections.map(baseName))];

// キーの選択肢: 確定タグのキー（自動のキーは除く）と、その段落（A, B も）で使っているキー
function sectionKeys(section) {
    const used = state.phrases.filter(p => p.key && baseName(p.section) === section && !state.autoKeys.includes(p.key)).map(p => p.key);
    return [...new Set([...editKeys(section), ...used])];
}

// 語句の欄の文脈: key の語句（カンマで区切って何個でも。候補はその段落（A, B も）のそのキーの語句）。選んだ範囲は無いものとして見る
function keyPhraseContext(el, key) {
    const caret = el.selectionStart;
    const end = el.selectionEnd;
    const value = el.value.slice(0, caret) + el.value.slice(end);
    const before = value.slice(0, caret);
    const segment = before.lastIndexOf(',') + 1;
    const raw = before.slice(segment);
    const query = raw.trimStart();
    return {end, after: value.slice(caret), current: splitPhrases(value), cellPhrases: {}, mode: 'moving', key,
        query, queryStart: segment + (raw.length - query.length)};
}

const autoMarkContext = el => keyPhraseContext(el, $('autoMarkKey').value);

// 語句の操作の移動・置換でactionを選んだときの語句の欄の文脈: 欄の頭から打った所まで（カンマでは区切らない）で文を探す
// （bare: 文末の「.」を外して出す）。選んだ範囲は無いものとして見る
function sentenceFieldContext(el) {
    const caret = el.selectionStart;
    const end = el.selectionEnd;
    const value = el.value.slice(0, caret) + el.value.slice(end);
    const before = value.slice(0, caret);
    const query = before.trimStart();
    const queryStart = before.length - query.length;
    return {end, after: value.slice(caret), current: [], cellPhrases: {}, mode: 'sentence', key: '', bare: true, query, queryStart,
        typed: query, sentenceStart: queryStart};
}

// ---- 語句の操作（帯の「共用辞書へ」の右）: 選んだ行の段落のキーの語句を、移す・置換・追加・削除する。全選択のときは、
// 移す・置換は今までどおり開いているプロジェクトの全行と共用辞書（移すは、ほかの保存済みのプロジェクトも）、追加・削除は全行 ----

// 移す・置換は、段落のA, Bをまとめる（girl＝girl A・girl B）
const joinsSections = () => ['move', 'replace'].includes($('moveMode').value);

// 段落の選択肢: 移す・置換はA, Bを除いた名前、追加・削除は段落ごと。モードを変えたときは、選んでいた段落の名前に合わせる
// （girl B → girl → girl A）
function fillMoveSections() {
    const current = $('moveSection').value;
    const list = joinsSections() ? baseSections() : state.sections;
    const prefer = list.includes(current) ? current : joinsSections() ? baseName(current) : state.sections.find(s => baseName(s) === current);
    fillOptions($('moveSection'), list, prefer);
    fillMoveKeys();
}

// 移す・置換のキー: 段落のキー。actionはキーが無いので「（キーなし）」だけ（文の置き換えは置換で）
const moveKeys = section => (section === 'action' ? [''] : sectionKeys(section));

// キーの選択肢（移す・置換は段落のキー、追加・削除は確定タグ・使ったキー・（キーなし））。移す先は、移す元のほかのキー
function fillMoveKeys() {
    const section = $('moveSection').value;
    const keys = joinsSections() ? moveKeys(section) : bulkKeys(section);
    fillOptions($('moveFrom'), keys, null, keyLabel);
    fillOptions($('moveTo'), keys.filter(k => k !== $('moveFrom').value), null, keyLabel);
}

// モードに無い欄（移す先のキー・置換後の語句・→）は、場所を取ったまま隠す（style.cssのdata-mode）
function paintMoveMode() {
    $('moveForm').dataset.mode = $('moveMode').value;
}

const moveContext = el => keyPhraseContext(el, $('moveFrom').value);

// 実行が効く行: 全選択なら選んだ全行（移す・置換は、開いているプロジェクトの全行と共用辞書に効く）。そうでなければ、
// 選んだ行のうち表に見えている行
const phraseRows = () => (state.allSelected ? [...state.selected] : visibleIndexes().filter(i => state.selected.has(i)));

// 実行のボタンに、実行が効く行の数を出す（実行N行。押す前に、何行に効くかが分かる）
function paintMoveButton() {
    $('moveButton').textContent = `実行${phraseRows().length}行`;
}

// 実行: 全選択なら、移す・置換は全体、追加・削除は全行。そうでなければ、選んだ行のうち表に見えている行（phraseRows）
async function runPhraseOp() {
    commitEdit();
    const mode = $('moveMode').value;
    const rows = phraseRows();
    if (!rows.length) return setStatus('行を選んでください', 'error');
    await settled();
    if (mode === 'add' || mode === 'remove') return bulkEdit(mode, rows);
    const scope = state.allSelected ? null : rows;
    return mode === 'move' ? movePhrases(scope) : replacePhrases(scope);
}

// 選んだ行だけを書き換えたあと（移す・置換で、全選択でないとき）: その行を描き直す（共用辞書は変えないので、候補の数だけ読み直す）
function rowsRewritten(res) {
    res.rows.forEach(replaceRow);
    setDirty(true);
    refreshWords();
}

// 移す: rowsは選んだ行（全選択ならnullで、開いているプロジェクトの全行・ほかの保存済みのプロジェクト・共用辞書）
async function movePhrases(rows) {
    const [section, from, to] = [$('moveSection').value, $('moveFrom').value, $('moveTo').value];
    if (!to) return setStatus(section === 'action' ? 'actionはキーが無いので、置換を使ってください' : '移す先のキーがありません', 'error');
    const phrases = splitPhrases($('movePhrase').value);
    const res = await postJson('/move_phrases', {section, from_key: from, to_key: to, phrases, ...(rows && {rows})});
    if (!res.success) return setStatus(res.message, 'error');
    $('movePhrase').value = '';
    paintWhitespace($('movePhrase'));
    const what = `${section}の${from}の${phrases.join('・')}を${to}に移しました`;
    if (rows) {
        rowsRewritten(res);
        return setStatus(`${what}（選んだ行のうち${res.changed}行。保存はまだです）`, 'ok');
    }
    if (res.changed) {
        setDirty(true);
        await refreshTable();
    }
    applyDictionary(res.dictionary);
    const where = [res.changed ? `開いているプロジェクトの${res.changed}行。保存はまだです` : '',
        res.other_rows ? `ほかの${res.other_projects}プロジェクトの${res.other_rows}行は書き換えて保存しました` : ''].filter(Boolean).join('。');
    setStatus(`${what}（${where || '共用辞書だけ'}）`, 'ok');
}

// 置換: その段落（A, B も）のキーの語句を、置換後の語句 1つにする（今ある語句でもよい）。候補を選ぶと行末に付く「, 」は外して送る
// actionはキーなしの文で、カンマで区切らず欄の全体を1つの文として送る（guy is standing, with bicycle。文末の「.」はサーバーで外して
// 比べ、置き換えた行の文は並べ直す）。rowsは移すと同じ
async function replacePhrases(rows) {
    const [section, key] = [$('moveSection').value, $('moveFrom').value];
    const value = $('movePhrase').value;
    const phrases = section === 'action' ? [value.replace(/[\s,]+$/, '').trim()].filter(Boolean) : splitPhrases(value);
    const to = $('moveNew').value.replace(/[\s,]+$/, '').trim();
    const res = await postJson('/replace_phrases', {section, key, phrases, to_phrase: to, ...(rows && {rows})});
    if (!res.success) return setStatus(res.message, 'error');
    for (const el of [$('movePhrase'), $('moveNew')]) {
        el.value = '';
        paintWhitespace(el);
    }
    const what = `${key ? `${section}の${key}` : section}の${phrases.join('・')}を${to}に置き換えました`;  // actionはキーなし
    if (rows) {
        rowsRewritten(res);
        return setStatus(`${what}（選んだ行のうち${res.changed}行。保存はまだです）`, 'ok');
    }
    if (res.changed) {
        setDirty(true);
        await refreshTable();
    }
    applyDictionary(res.dictionary);
    setStatus(`${what}（${res.changed ? `開いているプロジェクトの${res.changed}行。保存はまだです` : '共用辞書だけ'}）`, 'ok');
}

// ---- 動詞の形をそろえる（action の見出しの ⇄） ----

const VERB_FORM_NAMES = {progressive: 'is doing の形（girl is sitting.）', present: 'does の形（girl sits.）'};
const VERB_FORMS = {progressive: 'is doing', present: 'does'};

function verbSummary({counts, verbs, changes}) {
    if (!counts.progressive && !counts.present) return 'action に、形の分かる文がありません';
    if (verbs.some(verb => !verb.target)) return '同じ数の動詞があります。どちらにそろえますか？';
    if (!changes.length) return 'どの動詞も、1つの形にそろっています';
    return '動詞ごとに、多い方の形にそろえます';
}

// 同じ数の動詞があるとき: どちらにそろえるかのボタン（押すと、同じ数の動詞をその形にした案を出し直す）
function verbChoiceHtml() {
    return '<p class="verb-choice">' + Object.entries(VERB_FORM_NAMES).map(([target, name]) =>
        `<button type="button" data-target="${target}">${name}</button>`).join(' ') + '</p>';
}

// 動詞の件数の行: 原形・形ごとの数・そろえる形（同じ数で選んだ形には「同じ数」と添える。まだ決まらなければ出さない）
function verbHeadHtml({verb, progressive, present, target}) {
    const to = target ? ` → ${VERB_FORMS[target]}${progressive === present ? '（同じ数）' : ''}` : '';
    return `<h4 class="verb-head"><span class="verb-word">${escapeHtml(verb)}</span> ` +
        `is doing ${progressive}・does ${present}${to}</h4>`;
}

// 動詞ごとに、件数の行とその文（直す文はチェック入りで先に、迷う文はチェック無しで後に）。
// 2つの動詞が変わる文は両方の動詞に出る（data-i が同じで、チェックは共通）
function verbGroupsHtml(verbs, changes) {
    return verbs.map(verb => {
        const items = changes.map((change, i) => [change, i]).filter(([change]) => change.verbs.includes(verb.verb))
            .sort(([a], [b]) => b.sure - a.sure);
        return `<section class="verb-group">${verbHeadHtml(verb)}<ul class="verb-list">` + items.map(([change, i]) =>
            `<li class="${change.sure ? 'verb-sure' : 'verb-unsure'}"><label>` +
            `<input type="checkbox" data-i="${i}"${change.sure ? ' checked' : ''}> ` +
            (change.sure ? '' : '<span class="verb-mark">迷う</span> ') +
            `<span class="verb-name">${escapeHtml(change.name)}</span> ${escapeHtml(change.before)} → ` +
            `<b>${escapeHtml(change.after)}</b></label></li>`).join('') + '</ul></section>';
    }).join('');
}

async function openVerbForms() {
    commitEdit();
    await settled();
    if (await showVerbForms({})) $('verbDialog').showModal();
}

// 案を窓に出す（{target} を渡すと、同じ数の動詞をその形に）。同じ数の動詞の形が決まらなければ、どちらにするか聞く。出せなければ false
async function showVerbForms(payload) {
    const res = await postJson('/verb_forms', payload);
    if (!res.success) {
        setStatus(res.message, 'error');
        return false;
    }
    const ask = res.verbs.some(verb => !verb.target);  // 同じ数の動詞がある（案はまだ無い）
    state.verbChanges = res.changes;
    $('verbSummary').textContent = verbSummary(res);
    $('verbLists').innerHTML = verbGroupsHtml(res.verbs, res.changes) + (ask ? verbChoiceHtml() : '');
    $('verbApply').disabled = !res.changes.length;
    return true;
}

async function applyVerbForms() {
    const checked = new Set([...$('verbLists').querySelectorAll('input:checked')].map(box => Number(box.dataset.i)));
    const picked = [...checked].map(i => state.verbChanges[i]);
    $('verbDialog').close();
    if (!picked.length) return;
    const res = await postJson('/apply_verb_forms', {changes: picked.map(({index, before, after}) => ({index, before, after}))});
    if (!res.success) return setStatus(res.message, 'error');
    if (res.changed) {
        setDirty(true);
        await refreshTable();
    }
    setStatus(`${res.changed} 行の文の動詞をそろえました（保存はまだです）`, 'ok');
}

// ---- 大きい画像の窓（行のサムネイルの画像を押すと開く） ----
// 窓の大きさは画像に関わらず一定（←→と下のボタンの位置を変えない）。枠の左端・右端の←→（キーボードの←→も）で、表に見えている行
// （絞り込みに合う行）を表の順に移る（端の画像では止まる）。枠の下の「行へ」で背後の表をその行へ動かし、A〜L・★〜♤は、
// 見ている画像の行だけに付け外しする（行のマークのボタンと違い、選択中の全行には効かせない）
function openImage(index) {
    state.imageIndex = index;
    showImage();
    $('imageDialog').showModal();
}

function showImage() {
    const name = state.byIndex.get(state.imageIndex)['サムネイル'];
    $('imageTitle').textContent = name;
    $('imageFull').src = `/image/${encodeURIComponent(name)}`;
    paintImage();
}

// ←→（端なら押せない）・行へ（行が隠れていれば押せない）・枠の下のマーク（付いているものは押された見た目）を、見ている行に合わせる
function paintImage() {
    const row = state.byIndex.get(state.imageIndex);
    $('imagePrev').disabled = nextImage(-1) === null;
    $('imageNext').disabled = nextImage(1) === null;
    const shown = visibleIndexes().includes(state.imageIndex);
    $('imageJump').disabled = !shown;
    $('imageJump').title = shown ? '背後の表を、この画像の行へ動かす（列の見出しのすぐ下に出す。窓は開いたまま）'
        : 'この画像の行は、絞り込みか「削除済み表示」で隠れています';
    const group = (kind, on) =>
        `<span class="image-mark-group">${state.markChoices[kind].map((label, i) => markButton(kind, i, label, on(i))).join('')}</span>`;
    $('imageMarks').innerHTML = group('one', i => row.mark === i) + group('many', i => row.marks.includes(i));
}

// 見ている行から表の順にstep（-1か1）の向きで、いちばん近い表に見えている行（見ている行が絞り込みで隠れても、表の並びから探す）
function nextImage(step) {
    const order = state.rows.map(r => r.index);
    const visible = new Set(visibleIndexes());
    for (let i = order.indexOf(state.imageIndex) + step; i >= 0 && i < order.length; i += step) {
        if (visible.has(order[i])) return order[i];
    }
    return null;
}

function moveImage(step) {
    const index = nextImage(step);
    if (index === null) return;
    state.imageIndex = index;
    showImage();
}

// 行へ（A〜Lの左）: 背後の表を、窓で見ている画像の行へ動かす（列の見出しのすぐ下に出す）。窓は開いたまま
function jumpToImageRow() {
    commitEdit();
    showRowBelowHead(state.imageIndex, 0);
}

async function clickImageMark(button) {
    const rows = [state.imageIndex];
    const mark = Number(button.dataset.mark);
    await (button.dataset.kind === 'one' ? markOne(rows, mark) : markMany(rows, mark));
    if ($('imageDialog').open) paintImage();
}

// ---- つなぎ込み ----

function wire() {
    // 画像の画面の幅が変わったら（窓の幅・縦のスクロールバーの出入り・共用辞書の画面からの戻り）、空いた幅を配り直す
    // （picture の幅が変わると欄の高さが変わるので、サムネイルも測り直す）
    new ResizeObserver(() => requestAnimationFrame(fitColumns)).observe($('imagesView'));
    $('loadButton').addEventListener('click', guarded(() => loadDirectory()));
    $('renameProjectButton').addEventListener('click', openRenameDialog);
    $('renameDialog').addEventListener('close', () => {
        if ($('renameDialog').returnValue === 'rename') guarded(renameProject)();
    });
    $('browseButton').addEventListener('click', guarded(browseDirectory));
    $('imageDir').addEventListener('keydown', event => {
        if (event.key === 'Enter') guarded(loadDirectory)();
    });
    $('projectSelect').addEventListener('change', guarded(openProject));
    $('saveButton').addEventListener('click', guarded(save));
    $('removeDeadButton').addEventListener('click', guarded(removeDead));
    $('resumeButton').addEventListener('click', resume);
    $('tokenJumpButton').addEventListener('click', guarded(jumpToLongRow));
    $('draftBatch').addEventListener('click', event => {
        const button = event.target.closest('button[data-mode]');
        if (button) guarded(draftBatch)(button.dataset.mode);
    });
    $('draftStopButton').addEventListener('click', stopDraftBatch);
    $('verbApply').addEventListener('click', guarded(applyVerbForms));
    $('verbLists').addEventListener('click', event => {
        const choice = event.target.closest('.verb-choice button');
        if (choice) guarded(showVerbForms)({target: choice.dataset.target});
    });
    $('verbLists').addEventListener('change', event => {  // 2つの動詞に出る文は、どちらのチェックも同じに
        const box = event.target.closest('input[data-i]');
        if (box) $('verbLists').querySelectorAll(`input[data-i="${box.dataset.i}"]`).forEach(other => { other.checked = box.checked; });
    });
    $('freezeButton').addEventListener('click', guarded(freezeDictionary));
    $('showDead').addEventListener('change', toggleDead);
    $('sectionForm').addEventListener('submit', event => {
        event.preventDefault();
        guarded(addSection)();
    });
    // キャプションや辞書に入る欄は英字だけ。欄の input より先に直す（候補・高さ・印は直した文字で描く）。IME の変換中は待ち、確定したら直す
    document.addEventListener('input', event => {
        if (!event.isComposing && event.target instanceof Element && event.target.matches(ENGLISH_FIELDS)) keepEnglish(event.target);
    }, true);
    document.addEventListener('compositionend', event => {
        if (event.target instanceof Element && event.target.matches(ENGLISH_FIELDS) && keepEnglish(event.target)) {
            event.target.dispatchEvent(new Event('input'));
        }
    }, true);
    $('moveForm').addEventListener('submit', event => {
        event.preventDefault();
        guarded(runPhraseOp)();
    });
    // 語句の欄と置換後の語句の欄: 移動・置換の候補は、その段落（A, Bも）のそのキーの語句（actionは、文の全体とカンマの前までの文だけ）。
    // 追加・削除は入力欄と同じ候補（「.」で終えた所（文を書き終えた所）では出さない。actionの移動・置換も）。追加・削除はEnterで実行しない
    // （実行のボタンだけ。候補が出ていればEnterで選ぶ）
    for (const el of [$('movePhrase'), $('moveNew')]) {
        withWhitespaceMarks(el);
        el.addEventListener('input', () => {
            const section = $('moveSection').value;
            if (joinsSections() && section !== 'action') showSuggestions(el, section, moveContext);
            else if (el.value.slice(0, el.selectionStart).endsWith('.')) hideSuggestions();
            else showSuggestions(el, section, joinsSections() ? sentenceFieldContext : bulkContext);
        });
        el.addEventListener('keydown', event => {
            if (!handleSuggestKey(event) && event.key === 'Enter' && !joinsSections()) event.preventDefault();
        });
        el.addEventListener('blur', hideSuggestions);
    }
    $('moveMode').addEventListener('change', () => {
        fillMoveSections();
        paintMoveMode();
        hideSuggestions();
    });
    paintMoveMode();
    for (const select of [$('moveSection'), $('moveFrom')]) {
        select.addEventListener('change', () => {
            fillMoveKeys();
            hideSuggestions();
        });
    }

    // 絞り込みのボタン: 押すとその印の行だけ（☓ はその印の無い行だけ）、もう一度押すと外す
    // （設定の無い単語の①〜㉔と、その下の ☓ は、絞り込まずに案内だけ）
    $('markFilters').addEventListener('click', event => {
        const button = event.target.closest('.filter-btn');
        if (!button) return;
        const {kind} = button.dataset;
        const mark = button.dataset.mark === 'none' ? 'none' : Number(button.dataset.mark);
        if (kind === 'auto' && mark !== 'none' && !state.autoMarks[mark]) {
            setStatus('右クリックで、段落・キー・語句を選びます（その語句のある行に付きます）');
            return;
        }
        toggleFilter(kind, mark, mark === 'none' || button.classList.contains('without'));
    });
    // 単語のマーク: 帯の①〜㉔を右クリックで設定の欄を開く。欄の外を押すか Esc で閉じる
    $('autoMarks').addEventListener('contextmenu', event => {
        const button = event.target.closest('.auto-mark');
        if (!button) return;
        event.preventDefault();
        openAutoMarkForm(button);
    });
    $('autoMarkForm').addEventListener('submit', event => {
        event.preventDefault();
        guarded(saveAutoMark)();
    });
    $('autoMarkClear').addEventListener('click', () => guarded(sendAutoMark)(null));
    $('autoMarkForm').addEventListener('keydown', event => {
        if (event.key === 'Escape' && !event.defaultPrevented) closeAutoMarkForm();
    });
    document.addEventListener('mousedown', event => {
        const form = $('autoMarkForm');
        if (!form.hidden && !form.contains(event.target) && !$('suggestions').contains(event.target)) closeAutoMarkForm();
    });
    $('autoMarkSection').addEventListener('change', () => {
        fillAutoMarkKeys(null);
        hideSuggestions();
    });
    $('autoMarkKey').addEventListener('change', hideSuggestions);
    withWhitespaceMarks($('autoMarkPhrase'));
    $('autoMarkPhrase').addEventListener('input', () => showSuggestions($('autoMarkPhrase'), $('autoMarkSection').value, autoMarkContext));
    $('autoMarkPhrase').addEventListener('keydown', handleSuggestKey);
    $('autoMarkPhrase').addEventListener('blur', hideSuggestions);
    $('selectVisibleButton').addEventListener('click', selectVisible);
    $('selectAllButton').addEventListener('click', selectAll);
    document.querySelectorAll('.clear-marks .hold').forEach(button =>
        holdToRun(button, () => clearMarks(button.dataset.column), '0.7秒長押しすると、全行のマークを消します'));
    holdToRun($('deselectButton'), deselectAll, '0.7秒長押しすると、選択を解除します');
    holdToRun($('deleteImagesButton'), deleteImages, '0.7秒長押しすると、選んだ行の画像をごみ箱へ移します（行は削除済みになり、入力は残ります）');
    holdToRun($('clearRowsButton'), clearRows, '0.7秒長押しすると、選んだ行のキャプションを消します（マークは残ります）');
    document.addEventListener('keydown', handleMarkKey);

    $('gridBody').addEventListener('click', event => {
        const choice = event.target.closest('.choice');
        if (choice) {
            guarded(choose)(choice);
            return;
        }
        const markButton = event.target.closest('.mark-btn');
        if (markButton) {
            guarded(clickMark)(markButton);
            return;
        }
        const wordMark = event.target.closest('.mark-auto');
        if (wordMark) {
            guarded(putWordMark)(wordMark);
            return;
        }
        const draftButton = event.target.closest('.draft-btn');
        if (draftButton) {
            guarded(draftFill)(Number(draftButton.closest('tr').dataset.index), draftButton.dataset.mode);
            return;
        }
        if (event.target.closest('.clips')) {  // copy all・paste if formatted・del areaの行は、ボタンの外を押しても欄を開かない
            const clip = event.target.closest('.clips button:not(.del-area)');  // del areaは長押し（表の押下から）
            if (clip) guarded(clip.classList.contains('copy-all') ? copyAll : pasteFormatted)(clip);
            return;
        }
        const td = event.target.closest('td');
        if (!td) return;
        const index = Number(td.closest('tr').dataset.index);
        if (td.classList.contains('thumb')) {
            // 画像は大きい画像。画像とボタンの外（上の1行のトークン数・サムネイルの下の空き）は行を選ぶ
            if (event.target.tagName === 'IMG') openImage(index);
            else if (!event.target.closest('button')) selectRow(index, event);
        } else if (td.classList.contains('folded')) {
            openSection(td.dataset.section, index);
        } else if (td.classList.contains('cell')) {
            // ボタンのある欄（picture）は文字の部分だけで編集を始める（ボタンの間や余白の誤クリックで開かない）
            if (td.querySelector('.choices') && !event.target.closest('.text')) return;
            // 入力欄の中を押したら、押した所から打つ（フォーカスが入って、打っている欄になる）。入力欄の外は、最初の値の無いキーの欄から
            if (!event.target.closest('textarea')) startEdit(td);
        }
    });
    // copy all・paste if formatted・del areaを押しても、書いている欄からフォーカスを外さない（押した後で確定してから使う）。
    // 打っているpictureのボタンも同じ（外すと、確定で欄を描き直すので、押したボタンが消える）
    $('gridBody').addEventListener('mousedown', event => {
        const typing = event.target.closest('.choices') && event.target.closest('td') === state.editor?.td;
        if (event.target.closest('.clips') || typing) event.preventDefault();
    });
    // マウスを乗せた欄は入力欄に。押せば編集を始める所だけ（copy allなどの行と、pictureのボタンの所は除く）。
    // ボタンを押したまま（範囲を選んでいる間など）は変えない。マウスを動かしたときだけ見る（確定やスクロールで下の欄が変わっても、
    // 動かすまでは表示のまま。確定した結果が見え、スクロール中に開き直さない）
    $('gridBody').addEventListener('mousemove', event => {
        if (event.buttons) return;
        const td = event.target.closest('td.cell:not(.folded)');
        const editable = td && !event.target.closest('.clips') && (!td.querySelector('.choices') || event.target.closest('.text'));
        peekCell(editable ? td : null);
    });
    $('gridBody').addEventListener('mouseleave', () => peekCell(null));
    // 右端の列の欄はフォーカスしたら全体を選ぶ（すぐコピーできるように）
    $('gridBody').addEventListener('focusin', event => {
        if (event.target.matches('td.hint textarea')) event.target.select();
    });
    // ←apply（右端の列の欄の1行上）とdel area（copy allなどの行）: 0.7秒長押しで行う（行や欄を描き直すとボタンも新しくなるので、
    // 表の押下から渡す。行と段落は押したときに決める）
    $('gridBody').addEventListener('pointerdown', event => {
        const area = event.target.closest('.clips .del-area');
        if (area) {
            const index = Number(area.closest('tr').dataset.index);
            const section = area.closest('td.cell').dataset.section;
            holdPress(area, () => deleteArea(index, section), AREA_HINT);
            return;
        }
        const apply = event.target.closest('.apply-btn');
        if (!apply || apply.disabled) return;
        const index = Number(apply.closest('tr').dataset.index);
        const source = apply.dataset.source;
        holdPress(apply, () => applyDraft(index, source), applyHint(source));
    });
    $('gridHead').addEventListener('click', event => {
        const fold = event.target.closest('.fold-section');
        if (fold) toggleSection(fold.closest('th').dataset.section);
        const view = event.target.closest('.side-view');
        if (view) switchSideView(view.dataset.view);
        if (event.target.closest('.fold-side')) toggleSide();
        if (event.target.closest('.thumb-zoom')) toggleThumbZoom();
        if (event.target.closest('.verb-forms')) guarded(openVerbForms)();
        const button = event.target.closest('.remove-section');
        if (button) guarded(removeSection)(button.closest('th').dataset.section);
    });
    $('gridHead').addEventListener('dblclick', event => {
        const name = event.target.closest('.section-name:not(.fixed)');
        if (name) guarded(renameSection)(name.closest('th').dataset.section);
    });

    // 候補をクリックしても入力欄のフォーカスを外さない
    $('suggestions').addEventListener('mousedown', event => event.preventDefault());
    $('suggestions').addEventListener('click', event => {
        const li = event.target.closest('li');
        if (li && state.suggest) accept(state.suggest.items[Number(li.dataset.i)]);
    });

    $('imageDialog').addEventListener('click', event => {
        if (event.target === $('imageDialog')) $('imageDialog').close();
    });
    $('imageDialog').addEventListener('close', () => { state.imageIndex = null; });
    $('imagePrev').addEventListener('click', () => moveImage(-1));
    $('imageNext').addEventListener('click', () => moveImage(1));
    $('imageJump').addEventListener('click', jumpToImageRow);
    $('imageMarks').addEventListener('click', event => {
        const button = event.target.closest('.mark-btn');
        if (button) guarded(clickImageMark)(button);
    });
    // 大きい画像の窓を開いている間は、キーボードの←→で前後の画像へ（修飾キーとの組み合わせは使わない）。端で→が押せなくなると
    // フォーカスが窓の外へ出ることがあるので、窓でなくdocumentで受ける
    document.addEventListener('keydown', event => {
        if (!$('imageDialog').open || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
        if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
        event.preventDefault();
        moveImage(event.key === 'ArrowLeft' ? -1 : 1);
    });
    document.addEventListener('keydown', event => {
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
            event.preventDefault();
            guarded(save)();
        }
    });
    window.addEventListener('beforeunload', event => {
        if (state.dirty) {
            event.preventDefault();
            event.returnValue = '';
        }
    });
}

wire();
toggleDead();
guarded(refreshProjects)();
