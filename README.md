# Universal Video Production Blueprint

A generalization of the supplied Mac production kit: narration master, timed scenes, resumable media acquisition, frame-accurate FFmpeg assembly, subtitles, audio layers, source provenance, and technical QA. Topic, content purpose, duration, aspect ratio and providers are no longer hardcoded. No original FBI narration, prompts or archive references are redistributed.

## Cinematic script generator (v2)

Load `VIDEO_SCRIPT_GENERATOR.md` as the script generator system prompt alongside `SKILL.md` and the project configuration. The expanded manifest contains scene-dependent cinematography, visual action, continuity and audio direction. The new project template enables `creative.require_cinematic_direction` so incomplete shot metadata fails preflight. Legacy configurations without this flag remain compatible. Camera directions must be included in the provider `prompt`; FFmpeg does not synthesize those camera moves. Native HD source footage is preferred, but the final output resolution does not prove source detail.

## Quick start

Requires Python 3.10+ and FFmpeg/ffprobe (FFmpeg with libass for burned captions; drawtext for provenance labels). macOS: `brew install ffmpeg`. Verify `ffmpeg -encoders` before enabling hardware acceleration. No Python dependencies.

1. Copy `project.template.json` to `project.json` and `scene_manifest.template.json` to `scene_manifest.json`.
2. Edit the brief, choose `vertical` (1080x1920) or `landscape` (1920x1080), FPS and target runtime. A null resolution uses the orientation default. A null duration uses measured master audio length.
3. Follow `SKILL.md` to create narration, aligned captions, the full scene plan and the media files. The included manifest is one example shot, not a full 60-second timeline. Replace all placeholders. Source audio duration must match the target within configured tolerance; scene end must match the measured source audio to 5 ms. No silent narration retiming.
4. Execute:

```sh
python3 render_video.py project.json --check
python3 render_video.py project.json --generate-only  # optional configured provider
python3 render_video.py project.json --assemble-only  # use supplied media only
# Or run both stages:
python3 render_video.py project.json
```

For a second orientation, duplicate the config/manifest, revise per-shot composition/assets, and set a distinct output directory. Existing cached normalized clips are reused only if their media hash and rendering settings match.

## Output

`output/final.mp4` (H.264/AAC, faststart), `output/asset_ledger.json`, `output/qa_report.json`, and a reusable per-scene `output/cache/`. Input audio and captions remain unchanged on disk. Audio in MP4 is AAC, not bit-identical PCM. A separate narration-only AAC track is included if audio layers are mixed and `keep_master_track` is true. Time is quantized to the nearest video frame.

## Provider adapter

The optional `provider.argv` array invokes an executable directly with no shell. It must create the exact asset path in `{output}`. Example contract (not an included or preinstalled generator):

```json
{"argv": ["python3", "my_verified_provider_adapter.py", "--prompt", "{prompt}", "--duration", "{seconds}", "--aspect", "{aspect_ratio}", "--seed", "{seed}", "--output", "{output}"], "timeout_seconds": 1800}
```

Replace the adapter with the actual verified local/cloud implementation. Provider seconds are rounded up to whole seconds, then footage is trimmed to the actual allocated frames. Existing media can be supplied without an adapter. The original Phosphene command was specific to the user's Mac and fixed 5-second LTX jobs; this template does not assume undocumented portrait or duration flags. It also does not automatically fetch archive/stock assets, generate TTS, run STT, or write topic-specific prompts without an agent implementing `SKILL.md`.

## Audio, effects and captions

Set `audio.layers` to optional music and pre-timed SFX WAV/MP3 files. The input master remains unchanged. Use grouped SRT or aspect-specific karaoke ASS for burned captions. Selectable caption tracks are SRT converted to MP4 mov_text. Verify actual caption safe zones and listening synchronization. Still images are held as static shots (the original kit's image zoom-pan is not implemented). Cuts are hard cuts; advanced transitions require pre-rendering or an extension. Source image/video can be reframed with `cover` or padded using `contain`.

## QA limits

Technical validation is not editorial approval. Check content quality, source rights, timing, audio balance, and platform safe zones manually. Asset rights fields are user/agent attestations, not independently verified by the renderer. `--check` reports missing assets without generating them; actual assembly fails if any asset remains absent. A provider job may have a cost; configure and authorize it before enabling. The portable renderer is tested by `smoke_test.py` with synthetic test-only fixtures. No real AI generation, Canva editing or macOS hardware acceleration is exercised by that test.


## Mandatory sequential I2V continuity (v3)
Classify each shot as `continuity.mode: "hard_cut"` (independent shot) or `"continue"` (uninterrupted action). For a continuation, set `continuity.previous_scene_id` to the immediately preceding shot ID. A continuous action always uses `continue`; reserve hard cuts for intentionally different coverage, time or place. The first shot must be a hard cut. In the continuation prompt, explicitly instruct the model to begin from the supplied image, preserve identity, wardrobe, props, environment, lighting, camera pose and movement direction, and continue the unfinished physical action without resetting or replaying it. Plan camera motion compatible with that starting frame. Retain realistic cinematic motion and orientation-specific Full HD defaults.

Execute shots in dependency order. Normalize the preceding clip to its actual timeline duration, crop and FPS, then extract its exact final frame as a lossless PNG before captions are composited. The renderer saves this to `output/continuity/`, then passes `{start_image}` to `provider.i2v_argv`, a separate image-to-video command adapter. It must create `{output}` and actually use the PNG as its first-frame conditioning input. A text-only fallback is forbidden. Example adapter structure (illustrative, not a verified provider CLI): `["python3", "my_i2v_adapter.py", "--image", "{start_image}", "--prompt", "{prompt}", "--seconds", "{seconds}", "--output", "{output}"]`. Provider-specific capabilities must be verified. `--generate-only` also normalizes clips to support this dependency; it does not assemble the final MP4. `--assemble-only` checks existing assets and reference provenance without generating. Generated continuation assets get a `.continuity.json` sidecar with reference, request and asset checksums; existing manually generated clips must declare matching `continuity.reference_sha256` and `continuity.asset_sha256`. These are attestations, not proof of model conditioning. If a predecessor or request changes, move stale continuation assets/sidecars aside and regenerate downstream in order; no silent stale reuse. A preceding visibly labeled shot is rejected for continuation to prevent carrying baked text into the generator; prepare a clean reference/source shot first. Captions are composited only after scene assembly.

QA: compare the actual last frame of shot N to the first frame of shot N+1, inspect motion across the seam, check lighting, camera geometry, identity and props, and reject visual discontinuity. A matching reference hash does not guarantee a visually seamless model output. Regenerate failed continuations. Only independent chains may run in parallel; never generate downstream continuous shots before their upstream frame exists.

## Static frontend and LLM gateway (v4)

Run the local-only Framecraft studio (HTML/CSS/vanilla JS, Python standard library; no npm or pip install):

```sh
python3 studio.py
# Open http://127.0.0.1:8765 in your browser.
```

Choose OpenRouter, Gemini, OpenAI, OpenAI-compatible, Ollama Local, or Ollama Cloud. Enter a key or set the appropriate environment variable before launching: `OPENROUTER_API_KEY`, `GEMINI_API_KEY` (also `GOOGLE_API_KEY`), `OPENAI_API_KEY`, `COMPATIBLE_API_KEY`, `OLLAMA_LOCAL_API_KEY`, `OLLAMA_API_KEY`. Optional custom base URLs are available for OpenAI-compatible servers (include `/v1` or the provider's equivalent prefix) and local Ollama (e.g. `http://127.0.0.1:11434`). Use HTTPS for remote credential-bearing endpoints. Model discovery is live; if listing fails, enter a known chat-capable model ID. Model listing does not guarantee inference access or chat compatibility. API keys are held in gateway memory, not browser storage or project exports; they are transiently entered in the browser if using the key field. Restart the gateway to clear sessions. The service binds to loopback and rejects cross-origin POST requests; it is not intended for public hosting or multi-tenant use. Do not forward its port publicly. Cloud providers receive your brief and narration and may charge for inference. No automatic paid retry is performed.

The script generator receives `VIDEO_SCRIPT_GENERATOR.md` as its system instruction and the project brief plus required scene schema. It returns narration and a validated **provisional** shot timeline. It does not generate media, synthesize speech, perform factual research, or align actual audio. The studio enforces contiguous scene times, required cinematic fields, hard-cut/continuation classification, and immediate predecessor references. A continued clip's actual reference PNG is still created by the V3 renderer, not by the LLM. The export contains `project.json`, `scene_manifest.json`, `narration.txt`, `continuity_bible.json`, and preparation notes. Source provenance/rights remain blank on purpose. Create the actual narration, align the shot boundaries and captions to measured audio, acquire verified footage, and configure trusted T2V/I2V adapters before rendering. Large long-form requests may exceed a chosen model's output limit; split the planning workload outside the studio or select a suitable model.

To enable the dashboard's local renderer controls, restart with a **trusted, prepared** project configuration:

```sh
python3 studio.py --render-project /absolute/path/to/project.json
```

The browser can validate, generate assets, assemble, or run the complete render for that explicitly selected project. Logs are polled while a job runs. The result remains at the configured local output directory. Exported draft plans cannot automatically execute commands; the gateway does not accept executable paths or adapter commands from the LLM or browser. Inspect provider commands before enabling rendering. The selected local project is separate from the editable draft shown in the frontend. The existing renderer uses `provider.argv` and `provider.i2v_argv` for actual video generation. No TTS, STT, stock retrieval or specific Phosphene adapter is bundled.

Tests: `python3 studio_test.py` runs mocked provider adapter contract tests, local HTTP integration, export and validation. See `STUDIO_TEST_RESULTS.txt`. Real provider credentials/inference and browser visual QA were not tested (Chromium navigation blocked in the test environment).

Provider references: https://docs.ollama.com/cloud/api ; https://docs.ollama.com/api/tags ; https://docs.ollama.com/api/chat ; https://ai.google.dev/api/models ; https://ai.google.dev/api/generate-content ; https://openrouter.ai/docs ; https://developers.openai.com/api/reference/chat-completions/overview/ .

## Current runtime (V5 + Ergo + hosted UI)

The current studio supports streaming script and storyboard, uploaded narration or local Ergo-V3 MLX TTS, timestamp alignment, real Phosphene sequential generation, ordered preview clips, resumable projects and final MP4 assembly. Model discovery is automatic on provider switch, with confirmed free/local models first, and an exact-ID override. Missing provider credentials or unavailable endpoints are reported explicitly. See [Vercel deployment](VERCEL_DEPLOYMENT.md) for private worker configuration. Production outputs, local paths, secrets, model weights and logs are not part of the repository.

## OpenCode provider (free-only)

Set the private worker's OPENCODE_BASE_URL to the HTTPS OpenCode server origin, OPENCODE_USERNAME (default opencode), and OPENCODE_SERVER_PASSWORD in the worker environment or the local configuration files (opencode-base-url and opencode.password under ~/.config/framecraft/). Select OpenCode in the provider dropdown; optionally set AI_PROVIDER=opencode or the local default-provider file. The adapter calls the native OpenCode /api/provider catalog, admits connected OpenRouter and Zen models only when all published cost fields are zero, and rechecks before every prompt. It fails closed on missing prices and never chooses a paid fallback. Text updates from asynchronous sessions are forwarded incrementally through the existing production stream. Tool permission is denied at session creation; the server must confirm the restriction. Quota limits still apply.

## V6 audio-first production

For a new topic, the worker streams a concise editorial treatment, then the complete spoken script, synthesizes the script using Ergo-V3, and publishes a playable narration preview. Whisper timestamps and the measured master duration determine the complete storyboard. Uploaded audio bypasses topic-script generation and TTS; a saved failed narration can be reused. The planner validates small shot batches and retries invalid batches. Review supports prompt edits and shot splitting/merging. Draft and finish renders use separate takes and preserve approved shot seeds; LTX and H3 are supported. Standard-quality rendering remains dependent on installed model weights.

## Local PostgreSQL settings

Install PostgreSQL 17 on macOS with brew install postgresql@17, then run scripts/init-settings-db.sh. The studio startup script automatically starts the dedicated private cluster if needed. The database uses a Unix-domain socket, peer authentication and no TCP listener. Settings are stored in the framecraft database (studio_settings, one shared default profile for the trusted single-user worker). The sidebar Save Settings button saves the creative brief, model/endpoint choices per provider, voice, video engine, format and auto-render preference. It restores them on page load. Explicit provider credentials are saved separately in mode-0600 files under ~/.config/framecraft/credentials and tied to the chosen endpoint; they are never returned by the settings API or stored in PostgreSQL. They are not encrypted by this application. Existing environment credentials continue to work. Keep the worker private; this is not a multi-tenant account system. Uploaded media and generated takes are stored separately and are not settings. Run python3 settings_test.py with the local database running to test persistence against a temporary database.

## Cinematic direction v2 and topic persistence

The latest explicitly edited topic autosaves independently to PostgreSQL (studio_topic). A local pending draft survives a reload if the worker is temporarily unavailable. The regular settings save cannot overwrite a newer saved topic. The audio-first planner locks a shared visual continuity bible and validates scene-specific environment, camera, performance, lighting, sound and continuity instructions with contiguous local action timestamps. The schema is in cinematic_direction.schema.json; the runtime additionally validates action coverage against the actual duration. Full compiled LTX/H3 prompts and approved revisions are stored in cinematic_prompt_history, retrievable by production ID at /api/prompt-history/<id>. Sound instructions are retained as post-production directions; additional sound generation/mixing is not yet automated. Existing narration is authoritative. The local sampled-frame vision QA uses qwen3.5:4b through Ollama, checks decoded frames and stores observations; a clear failure triggers at most one corrective regeneration. Uncertain or failed reviews block assembly. Sampled vision does not establish complete temporal physics, sound accuracy or lip sync; editorial review remains necessary. No new model weights are required by this update.

## Automatic model routing and opening image
Automatic mode selects an advertised LTX or H3 engine per shot. Controlled close-ups and detail shots prefer LTX; longer or more complex motion prefers H3. Continuation shots retain the previous engine. Drafts prefer Quick (LTX) or Fast Draft (H3), and finishing requests Standard. These are local API preset names, not a verified mapping to the Phosphene UI's Flex or Faster Flex Turbo accelerators. Manual engine selection remains available. An optional PNG/JPEG/WebP upload (maximum 20 MiB) is fitted to the chosen aspect ratio and attached as the first shot's actual I2V start image. Its SHA-256 is verified at render time. It is not a general multi-reference identity-conditioning implementation. References remain private on the worker and are excluded from Git. Run model_reference_test.py and cinematic_pipeline_test.py to validate routing, reference ingestion and synthetic renderer handoff.
