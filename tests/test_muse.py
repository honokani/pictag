"""muse（ローカルで動かすllama-server。テストでは偽物）に、画像と頼む文を1回で送る"""
import base64

import pytest

from helpers import FakeMuse
from muse import answer_of, generate, request_body

JPEG = b"\xff\xd8\xff\xe0 fake jpeg"
ANSWER = "picture:\n  - place: hilltop"


@pytest.fixture
def muse():
    fake = FakeMuse(ANSWER)
    yield fake
    fake.close()


def test_request_body_puts_the_image_then_the_prompt_in_one_user_message():
    # museで画像を聞くときと同じ形: 画像（base64のJPEG）のブロック、そのあとに頼む文。システムプロンプトはsystemに。
    # 思考の深さはhigh（Claude Codeと同じoutput_config.effort。llama-serverがreasoning_effortにする）。
    # 長さの上限は思考も含めて32000トークン（思考が長くても切れないように。実際は待つ時間で止まる）
    assert request_body("muse-test", JPEG, "Write.", "Format:") == {
        "model": "muse-test", "max_tokens": 32000, "system": "Format:",
        "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                         "data": base64.b64encode(JPEG).decode()}},
            {"type": "text", "text": "Write."}]}],
        "output_config": {"effort": "high"}}


def test_answer_of_joins_the_text_and_leaves_out_the_thinking():
    response = {"content": [{"type": "thinking", "thinking": "Hmm."}, {"type": "text", "text": "picture:\n"},
                            {"type": "text", "text": "  - place: hilltop"}], "stop_reason": "end_turn"}
    assert answer_of(response) == "picture:\n  - place: hilltop"


def test_answer_of_without_text_is_an_error():
    # 長さの上限まで考えて、答えを書かなかったとき（思考だけ）と、答えが空のとき
    with pytest.raises(RuntimeError, match="長さの上限"):
        answer_of({"content": [{"type": "thinking", "thinking": "Hmm."}], "stop_reason": "max_tokens"})
    with pytest.raises(RuntimeError, match="空"):
        answer_of({"content": [{"type": "text", "text": " \n"}], "stop_reason": "end_turn"})


def test_generate_asks_the_running_model_once(muse):
    # 頼む相手は、そのとき動いているモデル（/v1/modelsの名前）。1回だけ頼み、答えの文面を返す
    assert generate(muse.url, JPEG, "Write.", "Format:") == ANSWER
    assert muse.requests == [request_body("muse-test", JPEG, "Write.", "Format:")]


def test_generate_reports_a_rejected_request(muse):
    # 断られたとき（400）は、サーバーのことばのまま知らせる
    muse.error = 'reasoning_effort "high" is not supported by the chat template'
    with pytest.raises(RuntimeError, match='reasoning_effort "high" is not supported by the chat template'):
        generate(muse.url, JPEG, "Write.", "Format:")


def test_generate_gives_up_after_the_timeout(muse):
    muse.delay = 2
    with pytest.raises(TimeoutError, match="0.5秒"):
        generate(muse.url, JPEG, "Write.", "Format:", timeout=0.5)


def test_generate_without_a_running_server_cannot_connect():
    # 動いていなければ繋がらない（OSError。時間切れではない）
    with pytest.raises(OSError) as raised:
        generate("http://127.0.0.1:9", JPEG, "Write.", "Format:")  # 誰も待っていないポート
    assert not isinstance(raised.value, TimeoutError)
