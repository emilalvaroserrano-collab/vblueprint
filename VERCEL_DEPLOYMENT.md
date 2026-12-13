# Vercel + private macOS worker

Import this repository into Vercel (Framework preset: Other). The root vercel.json builds only the static browser UI via node scripts/build-static.mjs and publishes dist/. No GPU, media, credentials or long-running jobs are hosted in Vercel.

## Connect the worker
1. On the Mac, configure the local Ergo checkout in ~/.config/framecraft/ergo-dir (or FRAMECRAFT_ERGO_DIR), start local Phosphene and Ollama, and run ./start_studio.sh. Use Python 3.10+, FFmpeg with libass, and local Whisper Small.
2. On your private tailnet, enable HTTPS Tailscale Serve for port 8765. Do not enable Funnel or a public tunnel: the worker is designed for a trusted single-user/private-network environment. Restrict tailnet ACLs to your authorized devices. HTTPS certificate setup may require tailnet administrator approval.
3. Put the exact HTTPS worker hostname (including port if nondefault) and any approved local HTTP host:port in ~/.config/framecraft/allowed-hosts (one per line). Add the exact Vercel deployment origin, e.g. https://your-project.vercel.app, to ~/.config/framecraft/allowed-origins. Restart the worker.
4. From a device connected to the private tailnet, open the Vercel frontend and enter the worker HTTPS origin in Connect private production worker. The browser connects directly; it may require local-network permission. If browser policy prevents cross-origin private-network access, open the worker UI directly.
5. Configure LLM keys on the worker using environment variables (or an OpenRouter key in ~/.config/framecraft/openrouter.key, mode 0600). No provider credentials should be stored in Vercel or Git. Select a provider and discover its models automatically; supply a key if missing. Free catalog prices are prioritized; local installed models are tagged local; unknown pricing/quota is not assumed free.

All production files remain on the worker. Existing jobs can be resumed with the saved project. Vercel alone cannot render AI footage; private HTTPS worker connectivity is required. The static build itself requires only Node.js. Use a stable Vercel origin, not a wildcard. Cross-origin downloads may open in the browser instead of downloading automatically.
