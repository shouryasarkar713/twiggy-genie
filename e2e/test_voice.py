"""Voice in the browser. The browser's speech APIs are replaced by scripted stand-ins (CI has no
microphone); everything after them is the real page and server."""
import io
import os
import struct
import wave

from playwright.sync_api import expect

from test_app import orders, sign_up

FAKE_SPEECH = """
(() => {
  window.spoken = []; window.cancels = 0; window.script = {words: "masala dosa", error: null, confidence: 0.9, hold: false};
  class Utterance { constructor(text) { this.text = text; } }
  window.SpeechSynthesisUtterance = Utterance;
  Object.defineProperty(window, "speechSynthesis", {configurable: true, value: {
    getVoices: () => [{name: "Test Indian English", lang: "en-IN"}, {name: "Test Hindi", lang: "hi-IN"}],
    speak: (u) => window.spoken.push({text: u.text, lang: u.lang}), cancel: () => { window.cancels += 1; }, onvoiceschanged: null }});
  class Recognition {
    start() {
      window.lastLang = this.lang;
      this.timer = setTimeout(() => {
        const s = window.script;
        if (s.error) { this.onerror({error: s.error}); return this.onend(); }
        const result = [{transcript: s.words, confidence: s.confidence}]; result.isFinal = true;
        this.onresult({results: [result]});
        if (!s.hold) this.onend();
      }, 50);
    }
    stop() { clearTimeout(this.timer); this.onend(); }
    abort() { clearTimeout(this.timer); this.onerror({error: "aborted"}); this.onend(); }
  }
  window.SpeechRecognition = window.webkitSpeechRecognition = Recognition;
})();
"""


def open_page(page, server, **profile):
    page.add_init_script(FAKE_SPEECH)
    sign_up(page, server, **profile)
    expect(page.locator("#mic")).to_be_visible()


def dictate(page, words, **extra):
    page.evaluate("(s) => Object.assign(window.script, s)", {"words": words, "error": None, "confidence": 0.9, "hold": False, **extra})
    page.locator("#mic").click()


def test_speech_fills_the_box_and_waits_for_send(page, server):
    open_page(page, server)
    dictate(page, "masala dosa")
    expect(page.locator("#input")).to_have_value("masala dosa")
    expect(page.locator("#voice-status")).to_contain_text("press Send")
    expect(page.locator(".msg.user")).to_have_count(0)  # nothing is sent by itself
    page.locator("#input").fill("Mujhe ek chicken biryani nahi, veg biryani chahiye")
    page.locator("#send").click()
    expect(page.locator(".msg.user")).to_have_text("Mujhe ek chicken biryani nahi, veg biryani chahiye")
    expect(page.locator(".trace")).to_contain_text("search_restaurants")


def test_a_spoken_yes_is_only_text_until_sent_and_then_follows_the_rules(page, server):
    open_page(page, server)
    dictate(page, "masala dosa")
    expect(page.locator("#input")).to_have_value("masala dosa")
    page.locator("#send").click()
    expect(page.locator("#messages")).to_contain_text('Say "yes" to place this order.')
    dictate(page, "yes")
    expect(page.locator("#input")).to_have_value("yes")
    assert orders(page, server) == []  # hearing "yes" places nothing
    page.locator("#send").click()
    expect(page.locator("#messages")).to_contain_text("Order placed!")


def test_spoken_allergy_is_enforced(page, server):
    open_page(page, server, allergens=())
    page.locator("#voice-options summary").click()
    page.locator("#voice-language").select_option("hinglish")
    dictate(page, "mujhe moongphali se allergy hai, peanut chikki order karo")
    expect(page.locator("#input")).to_have_value("mujhe moongphali se allergy hai, peanut chikki order karo")
    assert page.evaluate("window.lastLang") == "en-IN"
    page.locator("#send").click()
    expect(page.locator("#messages")).to_contain_text("Avoiding peanut")
    expect(page.locator("#cart")).to_contain_text("Empty")


def test_cancel_errors_and_low_confidence_keep_what_was_typed(page, server):
    open_page(page, server)
    page.locator("#input").fill("typed first")
    dictate(page, "ignored words", hold=True)
    expect(page.locator("#input")).to_have_value("typed first ignored words")
    page.locator("#voice-cancel").click()
    expect(page.locator("#input")).to_have_value("typed first")
    for error, shown in (("not-allowed", "permission was denied"), ("audio-capture", "No microphone"), ("no-speech", "No speech"),
                         ("network", "network")):
        dictate(page, "x", error=error)
        expect(page.locator("#voice-status")).to_contain_text(shown)
        expect(page.locator("#input")).to_have_value("typed first")
    dictate(page, "maybe dosa", confidence=0.3)
    expect(page.locator("#voice-status")).to_contain_text("check the text")


def test_replies_are_spoken_once_complete_and_can_be_stopped(page, server):
    open_page(page, server)
    page.locator("#voice-options summary").click()
    page.locator("#speak").check()
    page.locator("#input").fill("show my cart")
    page.locator("#send").click()
    expect(page.locator("button.speak")).to_have_count(1)
    assert [s["text"] for s in page.evaluate("window.spoken")] == ["Your cart is empty."]
    expect(page.locator("#voice-stop")).to_be_visible()
    before = page.evaluate("window.cancels")
    page.locator("#voice-stop").click()
    assert page.evaluate("window.cancels") > before
    expect(page.locator("#voice-stop")).to_be_hidden()
    page.locator("button.speak").click()
    assert len(page.evaluate("window.spoken")) == 2


def test_without_browser_speech_the_page_still_works(page, server):
    page.add_init_script("""delete window.SpeechRecognition; delete window.webkitSpeechRecognition;
        window.SpeechRecognition = undefined; window.webkitSpeechRecognition = undefined;
        Object.defineProperty(window, "speechSynthesis", {configurable: true, value: undefined});""")
    sign_up(page, server)
    expect(page.locator("#mic")).to_be_hidden()
    expect(page.locator("#voice-status")).to_contain_text("not available")
    page.locator("#input").fill("show my cart")
    page.locator("#send").click()
    expect(page.locator("#messages")).to_contain_text("Your cart is empty.")


def test_server_transcription_records_converts_and_fills_the_box(browser, server):
    """Real MediaRecorder and WAV conversion on the browser's synthetic microphone; the server's answer is stubbed."""
    launched = browser.browser_type.launch(channel=os.environ.get("E2E_BROWSER_CHANNEL") or None,
                                           args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
    context = launched.new_context()
    context.grant_permissions(["microphone"])
    page = context.new_page()
    uploads = []

    def answer(route):
        uploads.append(route.request.post_data_buffer)
        route.fulfill(json={"transcript": "do masala dosa", "provider": "nvidia", "model": "stub"})

    page.route("**/api/voice/status", lambda r: r.fulfill(json={"server_transcription": True, "provider": "nvidia", "model": "stub"}))
    page.route("**/api/voice/transcribe*", answer)
    page.add_init_script("window.SpeechRecognition = undefined; window.webkitSpeechRecognition = undefined;")
    sign_up(page, server)
    page.locator("#mic").click()
    expect(page.locator("#voice-status")).to_contain_text("Recording")
    page.wait_for_timeout(1200)
    page.locator("#mic").click()
    expect(page.locator("#input")).to_have_value("do masala dosa")
    with wave.open(io.BytesIO(uploads[0])) as clip:
        assert clip.getframerate() == 16000 and clip.getnchannels() == 1 and clip.getnframes() > 8000
        assert any(struct.unpack(f"<{clip.getnframes()}h", clip.readframes(clip.getnframes())))
    launched.close()
