# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions are in
`graphwalk.__version__`.

## [2.2.0] - 2026-12-04

The public interface only grows: `Rules` has two new fields, `prompt_savers` and
`inversions`, both after the others and with a default, so `Rules(...)` made with the 24
fields of 2.1 still works (it just has neither table); the module has the names
`PROMPT_SAVERS`, `INVERSIONS`, `RESOLUTION_SELECTOR` and `RESOLUTION_ASPECT_RATIOS`. The
output changes only where images were read wrongly or not at all, see below. Re-parse
indexed images to get the new values (README, "Refresh already-indexed images").

### Added

- `ImpactWildcardEncode` (Impact Pack) is a text encoder: it encodes its `populated_text`
  as it stands (in the mode `fixed` that can still be wildcard syntax). Before, the
  prompt of a graph that encodes through it was empty.
- The table `prompt_savers`. Where the conditioning path of a prompt is open (it ends
  at a node that is no text encoder, at a dead end, or at a text that does not resolve)
  and the picture was saved by `Image Saver`, or by `Image Saver Simple` through the
  `Image Saver Metadata` at its `metadata` input, the text at the connected `positive` (or
  `negative`) input is the prompt. It is only a fallback and never replaces a text. Not
  used: a text that is empty in the graph itself, a path that ends in a node that blanks
  the conditioning on purpose (any branch of a merge), a sampler or guider without that
  input (`BasicGuider` has no negative), a literal in the widget, the `parameters` chunk.
  `Image Saver (From Pipe)` is not read: the pipe can be edited on the way. The key
  takes a name or `null` per class; it does not conflict with `save_classes`.
- The table `inversions` (`BNK_Unsampler`, `FlipSigmas`): an inversion is never a first
  pass. It may be in any other table as well.
- `ResolutionSelector` (ComfyUI core) as the source of a width and height. The node has
  no such widgets, it calculates them from `aspect_ratio`, `megapixels` and `multiple`;
  the walker does the same sum. A label of the node it does not know, or an input that
  is missing or does not resolve, leaves the size empty, `multiple` too: a ComfyUI from
  before 2026-06-08 has none. `ResolutionSelector` is a class the code treats by name
  (`BUILT_IN_CLASSES`).

### Changed

- A graph with several samplers whose first pass has no recognised empty latent at the
  start of its way back (img2img, a size picker that has no `Empty…Latent…` name) gives
  seed, steps, CFG, sampler and scheduler of the sampler at the start of that way, the
  first pass; before, those of the sampler nearest the output, a hires or detailer pass
  with fewer steps and a seed of its own. An inversion on that way is not the first
  pass; where the inversion is the sampler nearest the output, that sampler is read as
  before. Prompts, model and LoRAs still come from the sampler nearest the output.
  Graphs with one sampler on the way, and those that start at a known empty latent
  (which already gave the first pass everywhere), are unchanged.

## [2.1.1] - 2026-12-03

Documentation only. The comments and docstrings of `graphwalk.py` no longer refer to files
that exist in one repository only (`main.py`, `README.md`, a test file), so that the file
reads the same wherever it is copied to. `format_a1111(info, resources=None)` is now shown
with its `resources` argument in the module docstring. No change to the code.

The copyright holder in `LICENSE`, `README.md`, `graphwalk.py` and `main.py` is now "knox", the name of the repository owner.

## [2.1.0] - 2026-12-03

The public interface only grows: `rules` is an optional argument and the new names are
added to `__all__`. The output is unchanged except for two nodes, see Removed.

### Added

- Node classes of your own as data: the `Rules` object (one field per class table, named
  as the table in lower case, immutable) and `DEFAULT_RULES`, the built-in classes.
  `extract_from_prompt(prompt, rules=None)` and `trace_from_prompt(prompt, rules=None)`
  take the rules the walk uses.
- `DEFAULT_RULES.extend(data)` adds classes to a `Rules` and returns new ones. Adding is
  not overriding: a class that is already known with another meaning is an error. The key
  and field lists (`TEXT_KEYS`, `IMAGE_INPUTS`, …) apply to every node and stay constants.
- `load_rules(path)` reads a JSON rules file (the keys are the 24 table names) and
  extends the defaults with it. The whole file is checked first; a wrong entry (unknown
  table, wrong form, a `Switch` with fields its kind does not use, a rule that names
  nothing, a conflict with a default) raises one `RulesError` that lists every problem,
  and nothing of the file applies. A class that is already in one table cannot be added
  to another, and neither can the classes the walker's code treats by name
  (`BUILT_IN_CLASSES`); the error names the table the class is in.
- `python3 graphwalk.py <image.png | prompt.json> --rules FILE`.
- IIB adapter: the variable `IIB_COMFYUI_PARSER_RULES` names a rules file. A missing
  variable means the default rules; an unreadable or invalid file is logged as a warning
  and the default rules apply, so parsing goes on.
- `tools/compare_versions.py --rules FILE` for the new version (for the old one too, if it
  has `load_rules`).

### Changed

- `tools/supported_nodes.py` reads `DEFAULT_RULES` and reports a `Rules` field that the
  README does not list.
- The walker reads its classes from `Rules`; the tables in `graphwalk.py` stay as the
  readable definition of the defaults.

### Removed

- `LLMPromptEnhancer` and `SaveImageNaming` are no longer built-in classes. Both are
  nodes that were never published; without a rule, the text is no longer read through
  `LLMPromptEnhancer` (its `prompt` input is not a generic text key), and
  `SaveImageNaming` as output node is only found where the generic rule for an `images`
  input that nothing else uses catches it. If you use such nodes, add them in a rules file:

  ```json
  {
    "text_passthrough": {"LLMPromptEnhancer": "prompt"},
    "save_classes": {"SaveImageNaming": "images"}
  }
  ```

  and set `IIB_COMFYUI_PARSER_RULES` to its path (see [Install](README.md#install)).

## [2.0.0] - 2026-11-22

The public interface of `graphwalk.py` (`extract_from_prompt`, `format_a1111` and the
other names in `__all__`) is unchanged, its result dict only gains `clip_skip`; the
output and the internals change. The internal functions of 1.x (`resolve_text`,
`collect_loras`, `get_scalar`, …) are gone.

### Changed

- **Breaking: the scheduler is its own key.** `Sampler: euler simple` is now
  `Sampler: euler, Schedule type: simple`, as A1111 writes it, and the metadata has a
  `Schedule type` entry. Images indexed with 1.x keep the old text until they are
  parsed again: re-parse them, see [Refresh already-indexed
  images](README.md#refresh-already-indexed-images-one-time).
- The sampler read is the one that made the saved picture, found from the output node
  back through decode and upscale to the first pass, instead of the first `KSampler` of
  the graph. Graphs with hires fix, refiner or detailer samplers can give other values
  than before.
- One walker with rule tables replaces the six resolvers of 1.x. Where a rule was
  guessed before, the value now stays empty (see Fixed).
- Prompt tags come from IIB's `parse_prompt` directly instead of a stand-in parameters
  line (IIB without `parse_prompt` keeps the old way).
- The README lists the supported nodes from the rule tables.

### Added

- `SamplerCustom` and `SamplerCustomAdvanced`, with guider, noise, sampler and sigmas
  nodes.
- Text encoders of newer models (Flux, SD3, HiDream, HunyuanDiT, Kandinsky 5, Lumina 2,
  PixArt, Qwen image edit, Hunyuan video) and empty latents of newer models; any
  `Empty…Latent…` node with `width` and `height` gives the size.
- Resources of Image Saver PNGs: `Model hash`, `Hashes`, `Lora hashes` and
  `Civitai resources`, in the metadata and in `extra`; `image_saver_resources()` reads
  them from an A1111 text.
- Clip skip: `clip_skip` in the result of `extract_from_prompt`, the negated layer of the
  first `CLIPSetLastLayer` on the CLIP path of the positive prompt's text encoder
  (through LoRA loaders, `Reroute`, switches and any node with a `clip` input), `None`
  without one; `Clip skip: N` in the parameters line and the metadata for N > 1, after
  `Model`, as A1111 writes it. It is not a tag, and the `Clip skip` of an Image Saver
  `parameters` chunk is not used.
- Trace mode: `python3 graphwalk.py <image.png | prompt.json> [--trace]` and
  `trace_from_prompt()`.
- `graphwalk.__version__`, `tools/supported_nodes.py`, more tests and CI on Python 3.10
  to 3.13.

### Fixed

- Display nodes (`easy showAnything`, `ShowText`, …) gave the value cached from an
  earlier run, which is stale once the source was edited. The input edge is followed
  first; the cached widget is only the fallback.
- Heuristics that returned wrong values now leave them empty:
  - switches are the ones in the `SWITCHES` table, not every class with "Switch" in its
    name; Impact switches without a usable `select` and unresolved `switch` flags select
    nothing instead of the first input or `on_false`;
  - a `seed` widget answers only a seed request, string fields read only `value`;
  - the `W×H` in a size label is read only at the end of an empty-latent `width` /
    `height` edge;
  - the model name comes from the model loaders (or `ckpt_name` / `unet_name` of an
    unknown source), not from any `model_name` widget;
  - an unknown node with several conditioning inputs is no longer followed half-way.
- A sampler whose inputs cannot be read gives no result (and so IIB's parser) instead of
  raising.

## [1.x]

Earlier: see git history.
