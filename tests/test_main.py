"""
Tests for the IIB adapter main.py. They need IIB (``scripts.iib``) and are skipped
without it. Run inside an IIB checkout / container, e.g.

    docker run --rm -v <this repo>:/app/plugins/comfyui_graphwalk:ro -w /app iib-local:latest \
        python -m unittest discover -s /app/plugins/comfyui_graphwalk/tests
"""

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

try:
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo
    from scripts.iib.parsers.model import ImageGenerationInfo
    from scripts.iib.tool import parse_generation_parameters
except Exception as exc:  # noqa: BLE001 - IIB not importable here
    raise unittest.SkipTest(f"IIB not importable: {exc}")

from graphs import (  # noqa: E402
    CIVITAI_NEW, CIVITAI_OLD, HASHES_NEW, LORA_HASHES_NEW, NEGATIVE, PARAMS_NEW, PARAMS_OLD, POSITIVE,
    basic_graph, node, ref,
)

_spec = importlib.util.spec_from_file_location("graphwalk_adapter_under_test", HERE.parent / "main.py")
adapter = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(adapter)


def lora_graph(name="styles/pastel_v1.5.safetensors", weight=0.8):
    g = basic_graph(model_ref=ref(6))
    g["6"] = node("LoraLoader", model=ref(1), clip=ref(1, 1), lora_name=name,
                  strength_model=weight, strength_clip=weight)
    return g


class AdapterCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.plugin = adapter.Main()

    def png(self, graph, name="a.png", parameters=None):
        info = PngInfo()
        info.add_text("prompt", json.dumps(graph))
        info.add_text("workflow", "{}")
        if parameters is not None:
            info.add_text("parameters", parameters)
        path = self.dir / name
        Image.new("RGB", (8, 12), "white").save(path, pnginfo=info)
        return path

    def parse(self, path):
        with Image.open(path) as img:
            self.assertTrue(self.plugin.test(img, str(path)))
            return self.plugin.parse(img, str(path))

    def lora_names(self, result):
        return [x["name"] for x in result.params.extra["lora"]]


class NormalImages(AdapterCase):
    def test_meta_pos_prompt_and_lora_match_the_text_round_trip(self):
        """For a plain graph the direct meta / LoRA list equal what IIB parses from the text."""
        graph = lora_graph()
        result = self.parse(self.png(graph))
        info = adapter.extract_from_prompt(graph)
        reference = parse_generation_parameters(adapter.format_a1111(info) + ", Source Identifier: ComfyUI")
        self.assertEqual(result.params.meta, reference["meta"] | {"final_width": 8, "final_height": 12})
        # The text round-trip loses the last phrase before the LoRA tags (see Loras).
        self.assertEqual(result.params.pos_prompt, reference["pos_prompt"] + [POSITIVE])
        self.assertEqual(result.params.extra["lora"], reference["lora"])
        self.assertEqual(result.params.extra["lyco"], reference["lyco"])
        self.assertEqual(self.lora_names(result), ["pastel v1.5"])
        self.assertEqual(result.params.meta["Size-1"], "512")
        self.assertEqual(result.params.meta["Source Identifier"], "ComfyUI")

    def test_scheduler_is_its_own_meta_key(self):
        result = self.parse(self.png(basic_graph()))
        self.assertEqual(result.params.meta["Sampler"], "euler")
        self.assertEqual(result.params.meta["Schedule type"], "normal")
        self.assertEqual(adapter.Main.extra_convert_to_tag_meta_keys, [])

    def test_raw_info_is_unchanged(self):
        result = self.parse(self.png(basic_graph()))
        self.assertEqual(
            result.raw_info,
            f"{POSITIVE}\nNegative prompt: {NEGATIVE}\n"
            "Steps: 20, Sampler: euler, Schedule type: normal, CFG scale: 7.5, Seed: 123, Size: 512x768, Model: apple_model"
            ", Source Identifier: ComfyUI",
        )

    def test_few_resolved_params_keep_meta_and_clean_prompts(self):  # finding 4
        g = basic_graph(steps=None, cfg=None, seed=None, sampler_name=None, scheduler=None)
        g["4"] = node("SomeUnknownLatent")
        result = self.parse(self.png(g))
        self.assertEqual(result.params.meta["Source Identifier"], "ComfyUI")
        self.assertEqual(result.params.meta["Model"], "apple_model")
        self.assertNotIn("source identifier", result.params.pos_prompt)
        self.assertEqual(result.params.pos_prompt, ["a red apple on a wooden table"])

    def test_no_params_at_all(self):  # finding 4
        g = basic_graph(steps=None, cfg=None, seed=None, sampler_name=None, scheduler=None)
        g["4"] = node("SomeUnknownLatent")
        g["1"]["inputs"]["ckpt_name"] = ""
        result = self.parse(self.png(g))
        self.assertEqual(result.params.meta["Source Identifier"], "ComfyUI")
        self.assertEqual(result.params.pos_prompt, ["a red apple on a wooden table"])

    def test_prompt_with_colons_stays_prompt(self):
        g = basic_graph()
        g["2"]["inputs"]["text"] = "hair: red, eyes: blue, skin: pale"
        result = self.parse(self.png(g))
        self.assertEqual(result.params.pos_prompt, ["hair", "eyes", "skin"])


def old_round_trip(info):
    """What the adapter yielded before ``parse_prompt`` was used directly: IIB's text
    round-trip with a stand-in parameters line. The reference for ``PromptTags``."""
    text = adapter._core.a1111_prompt_text(info, lora_separator=", ")
    params = parse_generation_parameters(f"{text}\nSteps: 0, Sampler: none, Seed: 0" if text else "Steps: 0, Sampler: none, Seed: 0")
    return {
        "pos_prompt": params["pos_prompt"],
        "lora": adapter._merge_loras(info, params["lora"]),
        "lyco": params["lyco"],
    }


PROMPTS = [
    POSITIVE,
    "a red apple, on a wooden table",
    "hair: red, eyes: blue, skin: pale",
    "(a red apple:1.2), [on a wooden table], {soft} light, (a red apple:1.2)",
    "a red apple\nsecond line, third phrase\n  indented line , last",
    "a red apple BREAK on a wooden table BREAK soft light",
    "a red apple，on a wooden table_with-dashes，， ,",
    "A Red Apple, a red apple, A RED APPLE",
    "a red apple <lyco:glaze_v2:0.6>, on a table <lora:typed_one:0.5>, <lora:Typed_One:0.9>",
    "<lora:only_a_tag:1> a red apple",
    "embedding:easy_neg, a red apple, ext: more text",
    "   ",
    "",
]


def tag_info(positive, negative="blurry", loras=()):
    return {"positive": positive, "negative": negative, "loras": list(loras)}


class PromptTags(unittest.TestCase):
    LORA_SETS = [
        [],
        [("styles/pastel_v1.5.safetensors", 0.8)],
        [("slider+plus_v2.safetensors", -0.5), ("it's-fine.safetensors", 0.75), ("Pastel_V1.5", 1)],
    ]

    def cases(self):
        for positive in PROMPTS:
            for loras in self.LORA_SETS:
                for negative in ("", "blurry, low quality\nsecond negative line"):
                    yield tag_info(positive, negative, loras)

    def test_parse_prompt_gives_the_old_round_trip_result(self):
        for info in self.cases():
            new = adapter._prompt_tags(info)
            new["lora"] = adapter._merge_loras(info, new["lora"])
            self.assertEqual(new, old_round_trip(info), info)

    def test_old_iib_without_parse_prompt_gives_the_same_result(self):
        with mock.patch.object(adapter, "parse_prompt", None):
            for info in self.cases():
                new = adapter._prompt_tags(info)
                new["lora"] = adapter._merge_loras(info, new["lora"])
                self.assertEqual(new, old_round_trip(info), info)

    def test_fixed_expectations(self):
        info = tag_info("(a red apple:1.2), on a wooden table_top, A Red Apple", "blurry",
                        [("styles/pastel_v1.5.safetensors", 0.8)])
        self.assertEqual(adapter._prompt_tags(info), {
            "pos_prompt": ["a red apple", "on a wooden table top"],
            "lora": [{"name": "pastel v1.5", "value": 0.8}],
            "lyco": [],
        })

    def test_negative_prompt_never_becomes_a_tag(self):
        tags = adapter._prompt_tags(tag_info(POSITIVE, "blurry, ugly"))
        self.assertEqual(tags["pos_prompt"], [POSITIVE])

    def test_whole_image_matches_the_old_round_trip(self):
        for loras in self.LORA_SETS:
            g = basic_graph()
            g["2"]["inputs"]["text"] = "a red apple, (on a wooden table:1.1), soft light"
            if loras:
                g["6"] = node("LoraLoader", model=ref(1), clip=ref(1, 1), lora_name=loras[0][0],
                              strength_model=loras[0][1], strength_clip=loras[0][1])
                g["9"]["inputs"]["model"] = ref(6)
            info = adapter.extract_from_prompt(g)
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            png = PngInfo()
            png.add_text("prompt", json.dumps(g))
            path = Path(tmp.name) / "a.png"
            Image.new("RGB", (8, 12)).save(path, pnginfo=png)
            plugin = adapter.Main()
            with Image.open(path) as img:
                result = plugin.parse(img, str(path))
            old = old_round_trip(info)
            self.assertEqual(result.params.pos_prompt, old["pos_prompt"])
            self.assertEqual(result.params.extra, {"lora": old["lora"], "lyco": old["lyco"]})


class Loras(AdapterCase):
    def test_negative_weight_and_odd_names_reach_the_lora_list(self):  # finding 11
        g = basic_graph(model_ref=ref(6))
        g["6"] = node("LoraLoader", model=ref(1), clip=ref(1, 1), lora_name="slider+plus_v2.safetensors",
                      strength_model=-0.5, strength_clip=-0.5)
        g["7"] = node("LoraLoaderModelOnly", model=ref(6), lora_name="it's-fine.safetensors", strength_model=0.75)
        g["9"]["inputs"]["model"] = ref(7)
        result = self.parse(self.png(g))
        self.assertEqual(
            result.params.extra["lora"],
            [{"name": "it's fine", "value": 0.75}, {"name": "slider+plus v2", "value": -0.5}],
        )

    def test_lora_tags_stay_in_the_prompt_text(self):
        result = self.parse(self.png(lora_graph()))
        self.assertIn("<lora:pastel_v1.5:0.8>", result.raw_info)

    def test_last_phrase_before_the_lora_tags_is_a_prompt_tag(self):
        g = lora_graph()
        g["2"]["inputs"]["text"] = "a red apple, on a wooden table"
        result = self.parse(self.png(g))
        self.assertEqual(result.params.pos_prompt, ["a red apple", "on a wooden table"])
        self.assertEqual(self.lora_names(result), ["pastel v1.5"])
        self.assertIn("on a wooden table <lora:pastel_v1.5:0.8>", result.raw_info)

    def test_lora_typed_in_the_prompt_text_is_kept(self):
        g = basic_graph()
        g["2"]["inputs"]["text"] = f"{POSITIVE}, <lora:typed_one:0.5>"
        result = self.parse(self.png(g))
        self.assertEqual(self.lora_names(result), ["typed one"])

    def test_names_match_what_iib_makes_of_the_tag(self):
        for stem in ("simple", "with_underscore-and-dash", "Mixed Case v1.5", "paren (v2)", "dir_style"):
            iib = parse_generation_parameters(f"a <lora:{stem}:0.7>\nSteps: 1, Sampler: x, Seed: 1")["lora"]
            self.assertEqual(iib, [{"name": adapter._iib_lora_name(stem), "value": 0.7}], stem)


RESOURCE_META_KEYS = ("Model hash", "Hashes", "Lora hashes", "Civitai resources")


def compact(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


class ImageSaver(AdapterCase):
    def baseline(self, graph=None):
        return self.parse(self.png(graph or basic_graph(), "base.png"))

    def with_chunk(self, text, graph=None):
        return self.parse(self.png(graph or basic_graph(), "saver.png", parameters=text))

    def test_current_form_adds_resources_to_meta_line_and_extra(self):
        result = self.with_chunk(PARAMS_NEW)
        meta = result.params.meta
        self.assertEqual(meta["Model hash"], "0a1b2c3d4e")
        self.assertEqual(meta["Hashes"], compact(HASHES_NEW))
        self.assertEqual(meta["Lora hashes"], LORA_HASHES_NEW)
        self.assertEqual(meta["Civitai resources"], compact(CIVITAI_NEW))
        extra = result.params.extra
        self.assertEqual(extra["model_hash"], "0a1b2c3d4e")
        self.assertEqual(extra["hashes"], HASHES_NEW)
        self.assertEqual(extra["lora_hashes"], {"pastel_v1": "1122334455", "other_one": "66778899aa"})
        self.assertEqual(extra["civitai_resources"], CIVITAI_NEW)
        line = result.raw_info.splitlines()[-1]
        self.assertTrue(line.startswith("Steps: 20, Sampler: euler, Schedule type: normal, CFG scale: 7.5, Seed: 123, "
                                        "Size: 512x768, Model hash: 0a1b2c3d4e, Model: apple_model, Hashes: \""), line)
        self.assertTrue(line.endswith(", Source Identifier: ComfyUI"), line)

    def test_older_form_adds_civitai_resources_only(self):
        result = self.with_chunk(PARAMS_OLD)
        self.assertEqual(result.params.meta["Civitai resources"], compact(CIVITAI_OLD))
        for key in ("Model hash", "Hashes", "Lora hashes"):
            self.assertNotIn(key, result.params.meta)
        self.assertEqual(set(result.params.extra) - {"lora", "lyco"}, {"civitai_resources"})

    def test_only_resources_come_from_the_chunk(self):
        base, saver = self.baseline(), self.with_chunk(PARAMS_NEW)
        keep = {k: v for k, v in saver.params.meta.items() if k not in RESOURCE_META_KEYS}
        self.assertEqual(keep, base.params.meta)
        self.assertEqual(saver.params.pos_prompt, base.params.pos_prompt)
        self.assertEqual(saver.params.extra["lora"], base.params.extra["lora"])
        self.assertEqual(saver.params.meta["Sampler"], "euler")  # the chunk says "Euler a"

    def test_missing_chunk_changes_nothing(self):
        base = self.baseline()
        again = self.parse(self.png(basic_graph(), "again.png"))
        self.assertEqual(again.raw_info, base.raw_info)
        self.assertEqual(again.params.meta, base.params.meta)
        self.assertEqual(set(again.params.extra), {"lora", "lyco"})

    def test_broken_chunks_change_nothing(self):
        base = self.baseline()
        for text in ("", "garbage", "Steps: 1, Hashes: {", 'a\nSteps: 20, Civitai resources: [{"x":, Model hash: ',
                     "Steps: " + "[" * 5000, "\x00\ufffd Steps: 1, Hashes: \"", "Negative prompt:"):
            result = self.with_chunk(text)
            self.assertEqual(result.raw_info, base.raw_info, text[:30])
            self.assertEqual(result.params.meta, base.params.meta, text[:30])

    def test_reading_the_chunk_never_fails_the_parse(self):
        with mock.patch.object(adapter._core, "image_saver_resources", side_effect=RuntimeError("boom")):
            result = self.with_chunk(PARAMS_NEW)
        self.assertEqual(result.raw_info, self.baseline().raw_info)

    def test_chunk_is_read_from_png_only(self):
        path = self.dir / "a.png"
        Image.new("RGB", (8, 12)).save(path)
        with Image.open(path) as img:
            img.info["parameters"] = PARAMS_NEW
            self.assertEqual(adapter._get_resources(img), adapter._core.image_saver_resources(PARAMS_NEW))
            img.format = "WEBP"
            self.assertEqual(adapter._get_resources(img), {})

    def test_graph_without_known_sampler_is_still_delegated(self):
        g = basic_graph()
        g["9"] = node("ImageInvert", image=ref(4))  # nothing that samples
        stub = mock.Mock()
        stub.parse.return_value = ImageGenerationInfo("from iib")
        with mock.patch.object(adapter, "_BuiltinComfyUIParser", stub):
            self.assertEqual(self.with_chunk(PARAMS_NEW, g).raw_info, "from iib")

    def test_line_survives_iibs_parser(self):
        """IIB's ``parse_generation_parameters`` reads the generated line back: same keys
        and values as the plugin's meta, no stray keys, resources whole."""
        for chunk in (PARAMS_NEW, PARAMS_OLD):
            result = self.with_chunk(chunk)
            iib = parse_generation_parameters(result.raw_info)["meta"]
            own = {k: v for k, v in result.params.meta.items() if not k.startswith("final_")}
            self.assertEqual(iib, own)
            for key in RESOURCE_META_KEYS:
                if key in own:
                    self.assertEqual(iib[key], own[key])
            self.assertEqual(json.loads(iib["Civitai resources"]), json.loads(compact(
                CIVITAI_NEW if chunk is PARAMS_NEW else CIVITAI_OLD)))

    def test_prompt_with_odd_characters_does_not_disturb_the_line(self):
        g = basic_graph()
        g["2"]["inputs"]["text"] = 'a "red" apple, Hashes: {x}, Steps: 5'
        result = self.with_chunk(PARAMS_NEW, g)
        self.assertEqual(result.params.meta["Hashes"], compact(HASHES_NEW))


class ClipSkip(AdapterCase):
    def graph(self, layer=-2):
        g = basic_graph()
        g["5"] = node("CLIPSetLastLayer", clip=ref(1, 1), stop_at_clip_layer=layer)
        g["2"]["inputs"]["clip"] = ref(5)
        return g

    def test_clip_skip_is_in_the_line_and_the_meta(self):
        result = self.parse(self.png(self.graph()))
        self.assertEqual(result.params.meta["Clip skip"], "2")
        self.assertTrue(result.raw_info.endswith("Model: apple_model, Clip skip: 2, Source Identifier: ComfyUI"),
                        result.raw_info)

    def test_clip_skip_one_and_no_layer_leave_it_out(self):
        for graph in (self.graph(-1), basic_graph()):
            result = self.parse(self.png(graph))
            self.assertNotIn("Clip skip", result.params.meta)
            self.assertNotIn("Clip skip", result.raw_info)

    def test_meta_equals_what_iib_reads_from_the_line(self):
        result = self.parse(self.png(self.graph()))
        iib = parse_generation_parameters(result.raw_info)["meta"]
        self.assertEqual(iib, {k: v for k, v in result.params.meta.items() if not k.startswith("final_")})
        self.assertEqual(iib["Clip skip"], "2")

    def test_it_is_no_tag_and_no_prompt_tag(self):
        result = self.parse(self.png(self.graph()))
        self.assertEqual(adapter.Main.extra_convert_to_tag_meta_keys, [])
        self.assertEqual(result.params.pos_prompt, [POSITIVE])
        self.assertEqual(set(result.params.extra), {"lora", "lyco"})

    def test_position_with_image_saver_resources_and_the_chunk_value_is_not_used(self):
        chunk = PARAMS_NEW.replace("Seed: 123", "Seed: 123, Clip skip: 5")
        result = self.parse(self.png(self.graph(), "saver.png", parameters=chunk))
        line = result.raw_info.splitlines()[-1]
        self.assertIn(", Model hash: 0a1b2c3d4e, Model: apple_model, Clip skip: 2, Hashes: \"", line)
        self.assertNotIn("Clip skip: 5", line)
        self.assertEqual(result.params.meta["Clip skip"], "2")
        plain = self.parse(self.png(basic_graph(), "saver2.png", parameters=chunk))
        self.assertNotIn("Clip skip", plain.params.meta)


class Fallback(AdapterCase):
    def no_sampler_graph(self):
        g = basic_graph()
        g["9"] = node("ImageInvert", image=ref(4))  # nothing that samples
        return g

    def test_graph_without_sampler_is_delegated_to_iibs_parser(self):  # finding 2
        stub = mock.Mock()
        stub.parse.return_value = ImageGenerationInfo("from iib")
        path = self.png(self.no_sampler_graph())
        with mock.patch.object(adapter, "_BuiltinComfyUIParser", stub):
            result = self.parse(path)
        self.assertEqual(result.raw_info, "from iib")
        stub.parse.assert_called_once()

    def test_core_exception_is_delegated_and_logged(self):  # findings 2, 15
        stub = mock.Mock()
        stub.parse.return_value = ImageGenerationInfo("from iib")
        path = self.png(basic_graph())
        with mock.patch.object(adapter, "_BuiltinComfyUIParser", stub), \
                mock.patch.object(adapter, "extract_from_prompt", side_effect=RuntimeError("boom")), \
                mock.patch.object(adapter.logger, "warning") as warn:
            result = self.parse(path)
        self.assertEqual(result.raw_info, "from iib")
        warn.assert_called_once()
        self.assertIn(str(path), warn.call_args.args)
        self.assertNotIn(POSITIVE, json.dumps([str(a) for a in warn.call_args.args]))

    def test_failing_fallback_gives_dimensions(self):  # finding 2
        stub = mock.Mock()
        stub.parse.side_effect = RuntimeError("boom")
        path = self.png(self.no_sampler_graph())
        with mock.patch.object(adapter, "_BuiltinComfyUIParser", stub):
            result = self.parse(path)
        self.assertEqual(result.params.meta, {"final_width": 8, "final_height": 12})

    def test_missing_fallback_gives_dimensions(self):
        path = self.png(self.no_sampler_graph())
        with mock.patch.object(adapter, "_BuiltinComfyUIParser", None):
            result = self.parse(path)
        self.assertEqual(result.params.meta, {"final_width": 8, "final_height": 12})

    def test_real_builtin_parser_does_not_raise(self):
        result = self.parse(self.png(self.no_sampler_graph()))
        self.assertIsInstance(result, ImageGenerationInfo)


class RulesFile(AdapterCase):
    """``IIB_COMFYUI_PARSER_RULES``: read once when the plugin loads; whatever it holds, parsing goes on."""

    ENV = "IIB_COMFYUI_PARSER_RULES"

    def prompter_graph(self):
        # The positive text comes through a node of our own: known only with a rule for it.
        g = basic_graph()
        g["5"] = node("MyPrompter", prompt=POSITIVE)
        g["2"]["inputs"]["text"] = ref(5)
        return g

    def load(self, **env):
        """A fresh copy of the adapter as IIB loads it, under this environment; returns it and the log calls."""
        spec = importlib.util.spec_from_file_location("graphwalk_adapter_rules_test", HERE.parent / "main.py")
        module = importlib.util.module_from_spec(spec)
        with mock.patch.dict("os.environ", env), \
                mock.patch.object(adapter.logger, "info") as info, \
                mock.patch.object(adapter.logger, "warning") as warn:
            if not env:
                os.environ.pop(self.ENV, None)
            spec.loader.exec_module(module)
        return module, info, warn

    def rules_file(self, text, name="rules.json"):
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path

    def parse_with(self, module, graph):
        plugin = module.Main()
        path = self.png(graph)
        with Image.open(path) as img:
            return plugin.parse(img, str(path))

    def test_without_the_variable_the_defaults_apply_silently(self):
        module, info, warn = self.load()
        self.assertIs(module._rules, adapter._core.DEFAULT_RULES)
        info.assert_not_called()
        warn.assert_not_called()
        self.assertEqual(self.parse_with(module, self.prompter_graph()).params.pos_prompt, [])

    def test_empty_variable_is_the_same_as_missing(self):
        module, info, warn = self.load(**{self.ENV: "  "})
        self.assertIs(module._rules, adapter._core.DEFAULT_RULES)
        info.assert_not_called()
        warn.assert_not_called()

    def test_valid_file_adds_its_classes_and_says_so(self):
        path = self.rules_file(json.dumps({"text_passthrough": {"MyPrompter": "prompt"},
                                           "save_classes": {"MySaver": "images"}}))
        module, info, warn = self.load(**{self.ENV: str(path)})
        warn.assert_not_called()
        info.assert_called_once()
        line = info.call_args.args[0] % info.call_args.args[1:]
        self.assertEqual(line, f"ComfyUI Graph-Walk: rules from {path} (2 entries added to the defaults)")
        result = self.parse_with(module, self.prompter_graph())
        self.assertEqual(result.params.pos_prompt, [POSITIVE])
        self.assertIn(POSITIVE, result.raw_info)

    def test_broken_file_warns_with_every_error_and_the_defaults_apply(self):
        path = self.rules_file(json.dumps({"text_passtrough": {"MyPrompter": "prompt"},
                                           "save_classes": {"MySaver": 3}}))
        module, info, warn = self.load(**{self.ENV: str(path)})
        info.assert_not_called()
        warn.assert_called_once()
        message = warn.call_args.args[0] % warn.call_args.args[1:]
        self.assertIn(self.ENV, message)
        self.assertIn(str(path), message)
        self.assertIn("2 errors", message)
        self.assertIn("text_passtrough", message)
        self.assertIn("save_classes", message)
        self.assertIs(module._rules, adapter._core.DEFAULT_RULES)
        result = self.parse_with(module, basic_graph())
        self.assertEqual(result.params.pos_prompt, [POSITIVE])
        self.assertEqual(self.parse_with(module, self.prompter_graph()).params.pos_prompt, [])

    def test_a_file_with_many_errors_is_logged_in_part(self):
        path = self.rules_file(json.dumps({"cond_blank": [f"Bad{n}" for n in range(3)] + list(range(40)),
                                           "text_passthrough": {"X" * 3000: 1}}))
        module, info, warn = self.load(**{self.ENV: str(path)})
        warn.assert_called_once()
        message = warn.call_args.args[0] % warn.call_args.args[1:]
        self.assertIn("(41 errors)", message)
        self.assertIn("… and 31 more", message)
        self.assertLess(len(message), 3000)
        self.assertIs(module._rules, adapter._core.DEFAULT_RULES)

    def test_file_that_is_not_json_warns_and_the_defaults_apply(self):
        path = self.rules_file("{not json")
        module, info, warn = self.load(**{self.ENV: str(path)})
        info.assert_not_called()
        warn.assert_called_once()
        self.assertIn("not valid JSON", warn.call_args.args[0] % warn.call_args.args[1:])
        self.assertEqual(self.parse_with(module, basic_graph()).params.pos_prompt, [POSITIVE])

    def test_missing_file_warns_and_the_defaults_apply(self):
        path = self.dir / "nowhere.json"
        module, info, warn = self.load(**{self.ENV: str(path)})
        info.assert_not_called()
        warn.assert_called_once()
        message = warn.call_args.args[0] % warn.call_args.args[1:]
        self.assertIn(self.ENV, message)
        self.assertIn(str(path), message)
        self.assertIs(module._rules, adapter._core.DEFAULT_RULES)
        result = self.parse_with(module, basic_graph())
        self.assertEqual(result.params.pos_prompt, [POSITIVE])

    def test_a_directory_instead_of_a_file_is_a_warning_too(self):
        module, info, warn = self.load(**{self.ENV: str(self.dir)})
        warn.assert_called_once()
        self.assertEqual(self.parse_with(module, basic_graph()).params.pos_prompt, [POSITIVE])

    def test_the_log_never_carries_prompt_text(self):
        path = self.rules_file(json.dumps({"text_passthrough": {"MyPrompter": "prompt"}}))
        module, info, warn = self.load(**{self.ENV: str(path)})
        levels = ("debug", "info", "warning", "error", "exception", "critical")
        with mock.patch.multiple(module.logger, **{level: mock.DEFAULT for level in levels}) as parsing:
            for graph in (self.prompter_graph(), basic_graph()):
                self.parse_with(module, graph)
        calls = info.call_args_list + warn.call_args_list
        for mocked in parsing.values():
            calls += mocked.call_args_list
        self.assertNotIn(POSITIVE, json.dumps([str(c) for c in calls]))


class WebpExif(AdapterCase):
    def webp(self, graph, name="a.webp"):
        import piexif

        exif = piexif.dump({"0th": {
            piexif.ImageIFD.Model: ("prompt:" + json.dumps(graph)).encode(),
            piexif.ImageIFD.Make: b'workflow:{"nodes": []}',
        }})
        path = self.dir / name
        Image.new("RGB", (8, 12), "white").save(path, exif=exif)
        return path

    def test_prompt_is_read_through_piexif(self):  # finding 14
        result = self.parse(self.webp(lora_graph()))
        self.assertEqual(result.params.meta["Model"], "apple_model")
        self.assertEqual(self.lora_names(result), ["pastel v1.5"])


if __name__ == "__main__":
    unittest.main()
