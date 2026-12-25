"""muse（ローカルで動かすMuse Glimmer。llama.cppのllama-server）で、空の欄を下書きする

- 動いているサーバーに、Anthropic互換のAPI（/v1/messages）で1回だけ頼む（ComfyUIのように2段にしない）。
  サーバーの起動・停止・モデルの入れ替えはしない（muse startで起動しておいたものに乗るだけ）
- 頼む相手は、そのとき動いているモデル（/v1/modelsの名前）。思考の深さはhigh（AnthropicのAPIと同じoutput_config.effortで
  送り、llama-serverがreasoning_effortにしてチャットのテンプレートに渡す）。温度などはサーバーの既定
- 送るもの: ComfyUIと同じシステムプロンプト（draft.system_prompt。指示文とひな形）と、画像（長辺1024pxのJPEGをbase64で）と、頼む文
  （draft.user_promptに、よく使う語句と、頼む文の直前に中身は画像からだけ書くという1文（CONTENT_RULE）も入れたもの）
"""
import base64
import json
import urllib.error
import urllib.request
from contextlib import contextmanager

DEFAULT_URL = 'http://127.0.0.1:8001'  # museのllama-server（museの設定のport）
EFFORT = 'high'  # 思考の深さ（museを-pで使うときと同じ。museのREADMEのとおり、このモデルの書式はlow・medium・high・xhighだけ）
MAX_TOKENS = 32000  # 長さの上限（思考も含めたトークン。思考が長くても切れないように大きくし、実際はTIMEOUTで止まる）
TIMEOUT = 600  # 答えを待つ時間（秒。ComfyUIの2段の合計と同じ）
MODELS_TIMEOUT = 10  # 動いているモデルを聞くときに待つ時間（秒）
# 頼む文の直前に足す1文（muse版だけ）: 中身（姿勢・表情・視線・動き・物）は画像からだけ書き、見本からは言い回しだけを取る。
# 指示文の「見本の語彙と細かさに合わせる」だけだと、同じ人物の見本が並んだとき、見えている物を落として見本の服の並びを写した
CONTENT_RULE = ('Write only what you can see in this image. Take wording from the examples, but never content: '
                'posture, expression, gaze, actions and objects must come from this image.')


def request_body(model, image, prompt, system):
    """/v1/messagesに送る中身: 画像（JPEGのバイト列）と頼む文を、ユーザーの1回の発言にする（museで画像を聞くときと同じ形）"""
    return {'model': model, 'max_tokens': MAX_TOKENS, 'system': system,
            'messages': [{'role': 'user', 'content': [
                {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg',
                                             'data': base64.b64encode(image).decode('ascii')}},
                {'type': 'text', 'text': prompt}]}],
            'output_config': {'effort': EFFORT}}


def answer_of(response):
    """答えの文面（textのブロックをつないだもの。思考のブロックは除く）。文面が無ければRuntimeError"""
    text = ''.join(block.get('text', '') for block in response.get('content', []) if block.get('type') == 'text')
    if text.strip():
        return text
    if response.get('stop_reason') == 'max_tokens':
        raise RuntimeError(f'museが長さの上限（{MAX_TOKENS}トークン）まで考えて、答えを書きませんでした')
    raise RuntimeError('museの答えが空でした')


def error_text(error):
    """断られたときの、サーバーのことば（{"error": {"message": …}}。読めなければ本文のまま）"""
    body = error.read().decode('utf-8', 'replace')
    try:
        message = json.loads(body).get('error', {}).get('message')
    except (ValueError, AttributeError):
        message = None
    return message or body.strip() or f'HTTP {error.code}'


@contextmanager
def translated(seconds):
    """サーバーとのやりとりの失敗を、知らせる形にする（断られたらRuntimeError、seconds秒で返らなければTimeoutError。
    繋がらなければOSErrorのまま）"""
    try:
        yield
    except urllib.error.HTTPError as e:
        raise RuntimeError(f'museでの実行に失敗しました: {error_text(e)}') from e
    except (TimeoutError, urllib.error.URLError) as e:
        if isinstance(e, TimeoutError) or isinstance(e.reason, TimeoutError):
            raise TimeoutError(f'museの答えが{seconds}秒で返りませんでした') from e
        raise


def call(url, payload=None, timeout=TIMEOUT):
    """サーバーにJSONで頼み、答えのJSONを返す（payloadが無ければGET）"""
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
    with translated(timeout), urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def running_model(url):
    """動いているモデルの名前（/v1/modelsの最初）"""
    models = call(f'{url}/v1/models', timeout=MODELS_TIMEOUT).get('data') or []
    if not models:
        raise RuntimeError('museのサーバーにモデルがありません')
    return models[0]['id']


def generate(url, image, prompt, system, timeout=TIMEOUT):
    """動いているモデルに、画像と頼む文を1回で送り、答えの文面を返す（繋がらなければOSError、断られたり答えが
    無かったりすればRuntimeError、時間切れはTimeoutError）"""
    payload = request_body(running_model(url), image, prompt, system)
    return answer_of(call(f'{url}/v1/messages', payload, timeout))
