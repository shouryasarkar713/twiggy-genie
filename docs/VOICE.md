# Voice

Voice is only a way in and out. It fills the message box and reads replies; it does not send, order or confirm.

```
microphone → browser recognition ──────────────┐
          └→ recording → WAV → /api/voice/transcribe ┤→ message box (editable) → Send → the normal Genie pipeline
reply text ← normal pipeline → Play button / auto-read (speech synthesis)
```

## Input

| Method | When | Where audio goes |
|---|---|---|
| Browser recognition | Chrome, Edge, Safari support it | the browser vendor's service, under its terms |
| Server transcription | chosen in Voice settings, or the only option | your server, then the configured provider |

Server providers (`STT_PROVIDER`): `nvidia` (NIM chat completions with an audio part, `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning`), `openai` (any `/audio/transcriptions` endpoint via `STT_BASE_URL`, `STT_API_KEY`, `STT_MODEL`), `none`. The default `auto` uses NVIDIA when `NVIDIA_API_KEY` is set. **If you do not want recordings sent to NVIDIA, set `STT_PROVIDER=none`.**

Recordings are converted to 16 kHz mono WAV in the page, limited to 60 seconds and 2 MB, checked for silence before leaving the server, and not stored.

Handled with a message, keeping what was typed: permission denied, no microphone, no speech, network failure, unsupported language or browser, timeout (20 s browser, 30 s recording), cancel, low confidence, provider failure.

## Language

Voice settings offer English (`en-IN`), Hindi (`hi-IN`) and Hinglish. Browser recognisers take one locale; Hinglish uses `en-IN` and will not get every code-mixed word right, which is why the text is shown for correction. Server transcription is told to keep Hinglish in Latin letters.

Typed or transcribed, Devanagari food and restriction words are romanised before the safety rules read them (`genie/nlu.py`). The word list is finite: an unusual Hindi phrasing can be missed by the code and rely on the model, so save allergies on your profile.

## Output

Speech synthesis uses the voices installed on the device, preferring Indian English; Devanagari parts use a Hindi voice if one exists, and the page says when none does. A reply is read only when complete. Stop is always available while speaking.

## Verified and not

- Automated: stand-ins replace the browser speech APIs; one test records with the browser's synthetic microphone and checks the WAV; the provider is a test double.
- Manual: NVIDIA transcription of two clips **synthesised by Windows** (English and Hinglish) returned the exact words.
- **Not verified:** a human voice, a physical microphone, how any installed voice sounds, iOS and Android.
