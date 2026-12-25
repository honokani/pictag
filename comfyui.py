"""ComfyUI（TextGenerate。Qwen3.5 9B に、テキストエンコーダーの LoRA を当てる）に、2段で下書きを頼む（--qwen）

- 1段目は思考オンで考えさせ、その思考を2段目（思考オフ）に渡してキャプションを書かせる。
  どちらの段にも、同じシステムプロンプト（draft.system_prompt）と、その行の画像を送る
- 温度は、考える1段目を0.9に上げ、答えを書く2段目は0.6にする。ほかの値はComfyUIの既定で、シードは頼むたびに引き直す
- 1段目に送るもの: 頼む文（draft.user_prompt。見本と、書いてあるものを入れたひな形と、誰がいるか）
- 2段目に送るもの: 1段目の思考（下書きだという見出しを付ける）と、よく使う語句（draft.words_block）と、
  最後に、下書きを画像と照らして、見えるものだけを属するキーに1回だけ書くよう頼む文
- ComfyUI の呼び方は pj_loratrain（loratrain/backends.py）と同じ。ComfyUI の起動・停止はしない（起動しておいたものに乗るだけ）
"""
import json
import random
import time
import urllib.request
import uuid

from draft import words_block

DEFAULT_URL = 'http://127.0.0.1:8189'
CLIP = 'qwen3.5_9b_int8_convrot.safetensors'  # Qwen3.5 9B
CLIP_TYPE = 'moss_image'  # CLIPLoader の type
TE_LORA = 'te/qwen35-9b-expanding_rank4_fp32.safetensors'  # テキストエンコーダーに当てる LoRA
TE_LORA_STRENGTH = 1.0
THINK_LENGTH = 1536  # 1段目（思考）の長さの上限（トークン。思考が途中で切れないように）
MAX_LENGTH = 700    # 2段目（答え）の長さの上限（トークン。キャプションの上限 507 に余裕を足す）
THINK_TEMPERATURE = 0.9   # 1段目（思考）の温度（考えている間だけ上げる）
ANSWER_TEMPERATURE = 0.6  # 2段目（答え）の温度
# 温度のほかに渡す値は、ComfyUIの既定（画面でSampling Modeをonにしたときと同じ）
SAMPLING = {'top_k': 64, 'top_p': 0.95, 'min_p': 0.05, 'repetition_penalty': 1.05, 'presence_penalty': 0.0}
SEED_LIMIT = 2 ** 64  # シードは0〜これ未満（TextGenerateの上限0xffffffffffffffffまで）
UPLOAD_FOLDER = 'pictag'  # ComfyUI の input/ の下に置く（同じ画像は上書きする）
TIMEOUT = 300       # 答えを待つ時間（秒。段ごと）

# 2段目で、1段目の思考の前に付ける見出しと、最後に付ける頼み方。思考は温度を上げて考えた下書きなので、推測・くり返し・
# 違うキーの語句が混じる。画像と照らし、見えるものだけを、属するキーに1回だけ書かせる（温度のことは書かず、してほしい
# ことを書く。「書くな」と頼むと軒並み no で返すので、書くものを頼む）
DRAFT_INTRO = ('Draft notes written while looking at this image (they may include guesses, repeated phrases and phrases '
               'under the wrong key):')
DRAFT_TASK = ('Write the caption from the draft notes. Check each phrase against the image, keep only what you can see, '
              'put it under the key it belongs to, and use it only once.')


def words_prompt(thinking, words):
    """2段目に渡す文: 見出し（DRAFT_INTRO）を付けた1段目の思考（下書き）のあとに、よく使う語句（words_block）を並べ、
    最後に、下書きを画像と照らして書くよう頼む（DRAFT_TASK）。語句が無ければ、見出しを付けた思考と頼み方だけ。
    思考が空なら（下書きが無いので）見出しも頼み方も付けず、語句だけ"""
    thinking = thinking.strip()
    block = words_block(words)
    if not thinking:
        return block
    return '\n\n'.join([DRAFT_INTRO, thinking, '---', *([block] if block else []), DRAFT_TASK])


def http_json(url, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def upload(url, image, name):
    """画像を ComfyUI の input/pictag/ に上書きで置き、LoadImage に渡す名前を返す"""
    boundary = uuid.uuid4().hex

    def field(key, value):
        return f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()

    body = b''.join([
        f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
        f'Content-Type: image/jpeg\r\n\r\n'.encode(), image, b'\r\n',
        field('subfolder', UPLOAD_FOLDER), field('overwrite', 'true'), f'--{boundary}--\r\n'.encode()])
    request = urllib.request.Request(f'{url}/upload/image', data=body,
                                     headers={'Content-Type': f'multipart/form-data; boundary={boundary}'})
    with urllib.request.urlopen(request, timeout=60) as response:
        saved = json.load(response)
    return f"{saved['subfolder']}/{saved['name']}" if saved.get('subfolder') else saved['name']


def sampling_inputs(temperature, seed):
    """TextGenerateのsampling_modeをonにして、温度とシードを渡す入力。DynamicComboの中の値は
    「sampling_mode.値の名前」の平らなキーで渡す（ComfyUIが辞書に組み直す）"""
    values = {'temperature': temperature, **SAMPLING, 'seed': seed}
    return {'sampling_mode': 'on', **{f'sampling_mode.{key}': value for key, value in values.items()}}


def comfy_graph(image_name, prompt, system, thinking, seed):
    """ComfyUI に送るノードのつながり: Qwen を読む → LoRA を当てる → 画像を読む → 文章を作る → 受け取る

    thinking が True なら1段目（思考オンで、思考を受け取る）、False なら2段目（思考オフで、生成テキストを受け取る）。
    温度は1段目がTHINK_TEMPERATURE、2段目がANSWER_TEMPERATURE。seedはその段のシード
    """
    def node(class_type, **inputs):
        return {'class_type': class_type, 'inputs': inputs}

    lora = {'loras.0.lora_name': TE_LORA, 'loras.0.strength': TE_LORA_STRENGTH, 'loras.0.enabled': True}
    sampling = sampling_inputs(THINK_TEMPERATURE if thinking else ANSWER_TEMPERATURE, seed)
    return {'clip': node('CLIPLoader', clip_name=CLIP, type=CLIP_TYPE, device='default'),
            'lora': node('LoadLoraTextEncoder', clip=['clip', 0], **lora),
            'img': node('LoadImage', image=image_name),
            'tg': node('TextGenerate', clip=['lora', 0], prompt=prompt, max_length=THINK_LENGTH if thinking else MAX_LENGTH,
                       **sampling, image=['img', 0], thinking=thinking, use_default_template=True,
                       system_prompt=system, mtp='auto'),
            'show': node('PreviewAny', source=['tg', 1 if thinking else 0])}


def new_seed():
    """段のシード（頼むたびに引き直す。同じ入力でも毎回違う文になる）"""
    return random.randrange(SEED_LIMIT)


def generate(url, image, name, prompt, system, words=(), timeout=TIMEOUT):
    """画像を送って Qwen に2段で書かせ、答えの文面を返す: 1段目（思考オン）に prompt を、2段目（思考オフ）に
    1段目の思考と、よく使う語句（words）を渡す。シードは段ごとに引き直す（失敗は RuntimeError、時間切れは TimeoutError。
    どちらも段ごと）"""
    image_name = upload(url, image, name)
    thinking = run(url, comfy_graph(image_name, prompt, system, thinking=True, seed=new_seed()), timeout)
    answer = comfy_graph(image_name, words_prompt(thinking, words), system, thinking=False, seed=new_seed())
    return run(url, answer, timeout)


def run(url, graph, timeout=TIMEOUT):
    """ノードのつながりを ComfyUI で実行し、受け取った文面を返す（失敗は RuntimeError、時間切れは TimeoutError）"""
    prompt_id = http_json(f'{url}/prompt', {'prompt': graph})['prompt_id']
    deadline = time.time() + timeout
    while time.time() < deadline:
        entry = http_json(f'{url}/history/{prompt_id}').get(prompt_id)
        status = (entry or {}).get('status', {})
        if status.get('completed') is not None:
            if status.get('status_str') != 'success':
                messages = status.get('messages', [])
                detail = messages[-1][1].get('exception_message', '') if messages else ''
                raise RuntimeError(f'ComfyUI での実行に失敗しました: {detail}'.rstrip(': '))
            return ''.join(entry['outputs']['show']['text'])
        time.sleep(0.25)
    raise TimeoutError(f'ComfyUI の答えが {timeout} 秒で返りませんでした')
