import io
import json
import os
import re
import shutil
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace

from caption_format import phrases_of, render_caption
from subjects import characters_of

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

# 段落を指定しないときの段落（新規プロジェクトの既定の段落にある）
SECTION = "girl"


def caption_of(text, section=SECTION):
    """1つの段落だけに入力したときのキャプション（人物の段落に入力があれば、picture に characters が付く）"""
    if section in ("picture", "action") or not phrases_of(text):
        return render_caption([(section, text)])
    return render_caption([("picture", f"characters: {characters_of([(section, text)])}"), (section, text)])


def word_tokenizer():
    """空白と記号で区切るだけの小さなトークナイザー（テスト用）"""
    tokenizer = Tokenizer(WordLevel({"[UNK]": 0}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = Whitespace()
    return tokenizer


def make_images(directory, specs):
    """specs: {ファイル名: (幅, 高さ)} または {ファイル名: ((幅, 高さ), (R, G, B))}"""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for name, spec in specs.items():
        size, color = spec if isinstance(spec[0], tuple) else (spec, (200, 100, 50))
        Image.new("RGB", size, color).save(directory / name)
    return directory


def touch_later(path, seconds=10):
    """mtime を未来へずらす（同一秒内の書き換えでも更新を検出させる）"""
    st = os.stat(path)
    os.utime(path, (st.st_atime + seconds, st.st_mtime + seconds))


def image_of(response):
    """画像レスポンスを PIL.Image にする"""
    assert response.status_code == 200, response.status_code
    return Image.open(io.BytesIO(response.data))


def copy_legacy_fixture(kind, base_dir):
    """旧版（SDXL 版）で作った dump（tests/fixtures/legacy_v0/<kind>）を base_dir へ配置する"""
    shutil.copytree(FIXTURES_DIR / "legacy_v0" / kind, base_dir, dirs_exist_ok=True)


def phrase_op(page, mode, section, key, phrase, target=None):
    """画面の2段目の帯の語句の操作で、モード（move・replace・add・remove）・段落・キー・語句を選んで入れ、実行を押す
    （target: 移すは移す先のキー、置換は置換後の語句）"""
    page.select_option("#moveMode", mode)
    page.select_option("#moveSection", section)
    page.select_option("#moveFrom", key)
    page.fill("#movePhrase", phrase)
    if mode == "move":
        page.select_option("#moveTo", target)
    if mode == "replace":
        page.fill("#moveNew", target)
    page.click("#moveButton")


class FakeComfy:
    """ComfyUI の代わり（/upload/image・/prompt・/history だけ）。受け取ったものを覚え、
    思考オンの頼み（1段目）には thinking を、思考オフの頼み（2段目）には answer を答える

    status を success 以外にすると、実行に失敗したことにする
    """

    def __init__(self, answer="", thinking="The girl stands on a hill and waves."):
        self.answer, self.thinking, self.status = answer, thinking, "success"
        self.uploads, self.prompts = [], []  # 受け取った画像（multipart のまま）と、送られたノードのつながり
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.handler())
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def handler(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, data):
                body = json.dumps(data).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if self.path == "/upload/image":
                    fake.uploads.append(body)
                    name = re.search(rb'filename="([^"]+)"', body).group(1).decode()
                    self.reply({"name": name, "subfolder": "pictag", "type": "input"})
                else:
                    fake.prompts.append(json.loads(body))
                    self.reply({"prompt_id": f"p{len(fake.prompts)}"})

            def do_GET(self):
                prompt_id = self.path.rsplit("/", 1)[-1]
                thinks = fake.prompts[int(prompt_id.removeprefix("p")) - 1]["prompt"]["tg"]["inputs"]["thinking"]
                status = {"completed": True, "status_str": fake.status,
                          "messages": [["execution_error", {"exception_message": "out of memory"}]]}
                text = fake.thinking if thinks else fake.answer
                self.reply({prompt_id: {"status": status, "outputs": {"show": {"text": [text]}}}})

        return Handler


class FakeMuse:
    """museのllama-serverの代わり（/v1/modelsと/v1/messagesだけ）。/v1/messagesに送られた中身を覚え、
    思考（thinkingのブロック）とanswer（textのブロック。空なら付けない）を答える

    errorを入れると、その文で400を返す（頼みを断ったとき）。delayは答えるまでに待つ秒
    """

    def __init__(self, answer="", model="muse-test"):
        self.answer, self.model, self.error, self.delay, self.stop_reason = answer, model, None, 0, "end_turn"
        self.requests = []  # /v1/messagesに送られた中身
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.handler())
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def handler(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, data, status=200):
                body = json.dumps(data).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except ConnectionError:  # 待ちきれずに切られたとき（時間切れのテスト）
                    pass

            def do_GET(self):
                if self.path != "/v1/models":
                    return self.reply({"error": {"code": 404, "message": "not found"}}, 404)
                self.reply({"object": "list", "data": [{"id": fake.model, "object": "model"}]})

            def do_POST(self):
                if self.path != "/v1/messages":
                    return self.reply({"error": {"code": 404, "message": "not found"}}, 404)
                fake.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                time.sleep(fake.delay)
                if fake.error:
                    return self.reply({"error": {"code": 400, "message": fake.error, "type": "invalid_request_error"}}, 400)
                text = [{"type": "text", "text": fake.answer}] if fake.answer else []
                self.reply({"id": "msg_1", "type": "message", "role": "assistant", "model": fake.model,
                            "content": [{"type": "thinking", "thinking": "Looking at the image."}, *text],
                            "stop_reason": fake.stop_reason})

        return Handler


class Api:
    """テスト用の薄い API ラッパー（レスポンスの JSON を返す）"""

    def __init__(self, client):
        self.c = client

    def post(self, url, payload=None):
        r = self.c.post(url, json=payload or {})
        assert r.status_code == 200, r.data
        return r.get_json()

    def load(self, image_dir):
        return self.post("/load_directory", {"image_dir": str(image_dir)})

    def open_project(self, name):
        return self.post("/load_existing_project", {"project_name": name})

    def rename_project(self, name):
        return self.post("/rename_project", {"name": name})

    def write(self, row_index, text, section=SECTION):
        return self.post("/update_text", {"row_index": row_index, "section": section, "text": text})

    def add_section(self, name):
        return self.post("/add_section", {"name": name})

    def bulk_add(self, rows, text, section=SECTION):
        return self.post("/add_phrase", {"rows": rows, "section": section, "text": text})

    def bulk_remove(self, rows, text, section=SECTION):
        return self.post("/remove_phrase", {"rows": rows, "section": section, "text": text})

    def save(self):
        return self.post("/save_data")

    def draft_fill(self, row_index, mode=None):
        """mode: mark_overwrite（既定。🔄）/ random_overwrite（🎲）/ mark_draft（📝）/ random_draft（🪙）"""
        return self.post("/draft_fill", {"row_index": row_index, **({"mode": mode} if mode else {})})

    def table(self):
        r = self.c.get("/get_table_data")
        assert r.status_code == 200, r.data
        return r.get_json()

    def rows(self):
        return self.table()["data"]

    def row_index(self, image_name):
        """画像名から行の index を引く（フロントが update_text に送る値）"""
        return next(r["index"] for r in self.rows() if r["サムネイル"] == image_name)

    def dictionary(self):
        r = self.c.get("/get_dictionary")
        assert r.status_code == 200, r.data
        return r.get_json()

    def phrases(self):
        """辞書の語句 {(段落, キー, 語句): 使用回数}"""
        return {(w["section"], w["key"], w["phrase"]): w["count"] for w in self.dictionary()["phrases"]}

    def words(self):
        """辞書の単語（キーなしの文から） {(段落, 単語): 使用回数}"""
        return {(w["section"], w["word"]): w["count"] for w in self.dictionary()["words"]}
