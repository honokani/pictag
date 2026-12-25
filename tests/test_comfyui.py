"""ComfyUI に2段で下書きを頼む（comfyui.py。--qwen）: 2段目に渡す文と、ComfyUI に送るノードのつながり
（ComfyUI に頼む API は、偽の ComfyUI で test_draft.py が試す）"""
from comfyui import comfy_graph, words_prompt


def test_words_prompt_gives_the_thinking_as_draft_notes_then_the_frequent_words_by_key_and_the_task():
    # 2段目には、1段目の思考に下書きだという見出しを付け（温度を上げて考えたので、推測・くり返し・違うキーの語句が混じる）、
    # ほかのキャプションでよく使う語句をキーごとに足し（キーの無い語句だけの段落は1行。表せなければ縛られずに書いてよい、と
    # 添える）、最後に、下書きを画像と照らして、見えるものだけを属するキーに1回だけ書くよう頼む
    words = [("picture", [("place", ["beach", "night"]), ("view", ["from side"])]),
             ("action", [("", ["girl waves", "guy sits."])]),
             ("girl", [("looks", ["smile"]), ("", ["girl is tall."])])]
    assert words_prompt("The girl is on a beach.", words) == (
        "Draft notes written while looking at this image (they may include guesses, repeated phrases and phrases "
        "under the wrong key):\n\n"
        "The girl is on a beach.\n\n---\n\n"
        "Words often used in other captions of the same set:\n"
        "picture:\n  place: beach, night\n  view: from side\n"
        "action: girl waves, guy sits.\n"
        "girl:\n  looks: smile\n  girl is tall.\n\n"
        "Use these words when they fit the image. If they cannot express something in the image, "
        "do not be bound by them and describe it in your own words.\n\n"
        "Write the caption from the draft notes. Check each phrase against the image, keep only what you can see, "
        "put it under the key it belongs to, and use it only once.")


def test_words_prompt_without_words_is_the_draft_notes_and_the_task():
    # 語句が無ければ、見出しを付けた思考と、頼む文だけ。思考が空なら（下書きが無いので）見出しも頼む文も付けず、語句だけ
    assert words_prompt("The girl is on a beach.", []) == (
        "Draft notes written while looking at this image (they may include guesses, repeated phrases and phrases "
        "under the wrong key):\n\n"
        "The girl is on a beach.\n\n---\n\n"
        "Write the caption from the draft notes. Check each phrase against the image, keep only what you can see, "
        "put it under the key it belongs to, and use it only once.")
    words_only = words_prompt("", [("girl", [("looks", ["smile"])])])
    assert words_only.startswith("Words often used") and "draft notes" not in words_only.lower()


def test_comfy_graph_thinks_first_then_writes_the_caption_without_thinking():
    # どちらの段も Qwen3.5 9B（moss_image）にテキストエンコーダーの LoRA を当て、同じ画像とシステムプロンプトを渡す。
    # 1段目は思考オンで、思考（2つ目の出力）を受け取る。2段目は思考オフで、生成テキスト（1つ目の出力）を受け取る
    first = comfy_graph("pictag/a.jpg", "ask", "system", thinking=True, seed=11)
    second = comfy_graph("pictag/a.jpg", "thought and words", "system", thinking=False, seed=22)
    for graph in (first, second):
        assert graph["clip"] == {"class_type": "CLIPLoader", "inputs": {
            "clip_name": "qwen3.5_9b_int8_convrot.safetensors", "type": "moss_image", "device": "default"}}
        assert graph["lora"] == {"class_type": "LoadLoraTextEncoder", "inputs": {
            "clip": ["clip", 0], "loras.0.lora_name": "te/qwen35-9b-expanding_rank4_fp32.safetensors",
            "loras.0.strength": 1.0, "loras.0.enabled": True}}
        assert graph["img"] == {"class_type": "LoadImage", "inputs": {"image": "pictag/a.jpg"}}
        tg = graph["tg"]["inputs"]
        assert (tg["clip"], tg["image"], tg["system_prompt"]) == (["lora", 0], ["img", 0], "system")
        assert (tg["use_default_template"], tg["mtp"]) == (True, "auto")
    assert (first["tg"]["inputs"]["prompt"], second["tg"]["inputs"]["prompt"]) == ("ask", "thought and words")
    assert (first["tg"]["inputs"]["thinking"], first["tg"]["inputs"]["max_length"]) == (True, 1536)
    assert (second["tg"]["inputs"]["thinking"], second["tg"]["inputs"]["max_length"]) == (False, 700)
    assert first["show"] == {"class_type": "PreviewAny", "inputs": {"source": ["tg", 1]}}
    assert second["show"] == {"class_type": "PreviewAny", "inputs": {"source": ["tg", 0]}}


def test_comfy_graph_thinks_at_temperature_0_9_and_writes_at_0_6():
    # 考える間（1段目）は温度を0.9に上げ、答え（2段目）は0.6で書く。温度のほかの値は ComfyUI の既定（画面で
    # Sampling Mode を on にしたときと同じ）。DynamicCombo の中の値は「sampling_mode.値の名前」の平らなキーで渡す
    def sampling(graph):
        return {key: value for key, value in graph["tg"]["inputs"].items() if key.startswith("sampling_mode")}

    defaults = {"sampling_mode.top_k": 64, "sampling_mode.top_p": 0.95, "sampling_mode.min_p": 0.05,
                "sampling_mode.repetition_penalty": 1.05, "sampling_mode.presence_penalty": 0.0}
    assert sampling(comfy_graph("pictag/a.jpg", "ask", "system", thinking=True, seed=11)) == {
        "sampling_mode": "on", "sampling_mode.temperature": 0.9, **defaults, "sampling_mode.seed": 11}
    assert sampling(comfy_graph("pictag/a.jpg", "thought", "system", thinking=False, seed=22)) == {
        "sampling_mode": "on", "sampling_mode.temperature": 0.6, **defaults, "sampling_mode.seed": 22}
