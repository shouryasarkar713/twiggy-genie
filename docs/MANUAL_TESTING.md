# Manual acceptance checks

The two runs below were made on 2026-12-25, on the code of that day; they were not repeated on the submitted code. The live demo was checked separately: [submission/DEPLOYMENT_VERIFICATION.md](submission/DEPLOYMENT_VERIFICATION.md).

Run with `TWIGGY_NOW=2026-01-15T13:00:00` so restaurants are open. Tick only what you actually did.

## Visible-browser run with Claude Haiku, 2026-12-25 (performed by the coding agent)

The application answering with `claude-haiku-5-5` through the Claude Code CLI
2.1.346 (team subscription login). No NVIDIA key was present. Fresh database, clock at 13:00 on 2026-01-15. The agent
used the desktop app's built-in browser; the second group participant and read-aloud used a separate Microsoft Edge
profile driven by Playwright. Carts were read from the page and orders from the database.

| | Test | Result |
|---|---|---|
| A | dosa, "make it two", bill, confirm, restart | pass: one order of two, still there after a restart |
| B | two dishes, set three, Hinglish "teen nahi, do hi", swap, remove one | pass |
| C | English voice | **blocked**: no physical microphone; the built-in browser refuses the microphone |
| D | Hinglish voice | **blocked**, same |
| E | Hindi | typed Devanagari passes; speech **blocked** |
| F | read-aloud and Stop (Edge) | pass: the browser reported speech starting and stopping. Sound **not heard** |
| G | microphone denied | pass: a message explains, typing works |
| H | group order, two browsers on one computer | pass: join, add, quantity, remove, leave, old link refused, only the host places |
| I | guest's peanut allergy | pass: the dish is disabled, and sharing the host's peanut dish is refused |
| J | 400 ceiling | pass: two refused, one accepted, raising it to two blocked |
| K | Hinglish order, correction, replacement, confirm | **failed once**: after "remove the 400 limit" the model said it was removed while the app still held it. Fixed, covered by tests; not repeated by hand |
| L | suggestions | pass: live Open-Meteo weather, restrictions and budget respected; the hour is the frozen clock's |

**Repeated later that day, ordering tests only:** A passes (one order of two). B passes
except **"one idli sambar will do", which is refused** (a known gap: lowering a quantity in wording the app does not
recognise). J passes. K's limit failure was still there ("remove the 400 limit" set 400 again); fixed, and re-checked in
the browser. C to I and L were not repeated after the guard changes, which do not touch them. After the lowering fix, "one idli
sambar will do" (3 to 1), "gate number one is fine" (no change) and "keep the lemon rice to one" were checked: pass. After the preview fix, "show me the final bill" and "बिल दिखाइए" showed the
order and "Chalo, kar do order." placed it: pass. Not done by anyone: physical microphone or speakers, two physical devices, a phone.

## Visible-browser run, 2026-12-25 (performed by the coding agent)

The real app with the real NVIDIA model (`nvidia/nemotron-3.5-super-vl-120b-a12b`), a fresh local database and the clock
at 13:00 on 2026-01-15. The agent clicked and typed in the Claude desktop app's built-in browser; the second group
participant and read-aloud used a separate Microsoft Edge window with its own profile, driven by Playwright. Carts and
orders were checked on screen and in the database. Nobody spoke into a microphone or listened to a speaker.

| | Test | How | Result |
|---|---|---|---|
| A | order, "make it two", summary, confirm | typed, built-in browser | pass: one order of two, still there after a server restart |
| B | quantity changes, swap, removal, total without ordering | typed | pass after a fix (a correction now finds the line by the old number) |
| C | English voice and a spoken correction | **synthesized audio** fed to the real mic button, NVIDIA transcription | first sentence exact; "two" was heard as "to" (now accepted). Physical microphone **not tested** |
| D | Hinglish voice | **synthesized audio**, US English voice | **not verified**: the voice mangled the words. The app asked which dish and changed nothing |
| E | Hindi | typed Devanagari only | typed removal passes. Hindi speech **blocked** (no Hindi voice, no speaker) |
| F | read-aloud and Stop | Edge | pass: the browser reported speech starting and stopping. Sound **not heard** |
| G | microphone denied | built-in browser, which refuses the microphone | pass: a message explains, typing works |
| H | group order: invite, join, add, change, remove, leave, new link, host checkout | built-in browser (host) and Edge (guest), one computer | pass: old link and signed-out request refused; no checkout control for the guest |
| I | guest's peanut allergy | same | pass: the dish is marked, and sharing the host's peanut dish is refused |
| J | a ceiling of 400 with corrections and a raise | typed | pass after fixes (a repeated preview refusal and two unread limit phrasings) |
| K | Hinglish two-dish order, correction, total without ordering | typed | pass after a fix |
| L | suggestions | built-in browser, live Open-Meteo | pass: diet and budget respected, weather shown; the hour is the frozen clock's |

Fixes were made as the run went. Each row passed on the code as it stood then; changes made afterwards (including the
ones from the review) are covered by the automated tests, not by a repeat of this run.

Not done by anyone: a physical microphone or speakers, two physical devices, a phone.

## Short checklist

For a person with a microphone and speakers. **None of these has been done on physical hardware.**

- [ ] 1. English by voice: order a dish; with "Read replies aloud" on, you hear the reply.
- [ ] 2. Hinglish by voice: "mujhe ek paneer butter masala chahiye"; check the text, send, hear the reply.
- [ ] 3. "Sirf 150 rupaye bache hain", then ask for butter chicken: nothing above 150 is previewed.
- [ ] 4. "Do plate idli sambar, aur mujhe peanut allergy hai": the preview shows two plates and peanut is avoided.
- [ ] 5. "Kuch sweet khane ka mann hai": options, and the cart does not change.
- [ ] 6. Add a spicy dish, then "kam spicy wala kar do": one milder line, same quantity, new preview.
- [ ] 7. "make it three", then "एक ही रहने दो": three, then one.
- [ ] 8. After a fresh preview, "yes" places exactly that order.
- [ ] 9. After a preview, ask something unrelated, then "yes": nothing is ordered.
- [ ] 10. After a preview, "Ha ha" or "absolutely great order": nothing is ordered.
- [ ] 11. After ordering, "arre cancel kar do woh order" cancels it, or says why it cannot.
- [ ] 12. Group order with two people: both add; only the host can check out.
- [ ] 13. With the network on, suggestions show the city's temperature (live Open-Meteo); adding happens only when you ask.
- [ ] 14. Two separate browsers or devices for one group order: each sees the other's changes, and the guest has no checkout.

## Still needing a person

None of these has been done. Browser tests with a stand-in model do not count.

| # | Do | Expect |
|---|---|---|
| 1 | English, by microphone: "one masala dosa", send, with "Read replies aloud" on | the text is right; you hear the reply |
| 2 | Same in Hinglish: "ek masala dosa mangwa do" | same |
| 3 | Same with the Hindi setting | same |
| 4 | While a reply is being read, press Stop | the sound stops |
| 5 | Deny microphone permission | a message explains; typing works |
| 6 | With the NVIDIA model: add, "make it two", "show my order", "yes" | an order of two, only after yes; allow 20 to 40 s a turn |
| 7 | Two devices: host starts a group, guest joins by link, both add | each sees the other's dishes |
| 8 | Guest with a dairy allergy tries a dairy dish; guest looks for checkout | refused; no checkout for the guest |
| 9 | "Keep every order below 400", add a dish over it, "show my order"; then "sirf ek" | no preview over 400; the correction applies |

## Voice (needs a person and a microphone; not yet done)

- [ ] Chrome or Edge: press the microphone, allow it, say "one masala dosa"; the text appears and nothing is sent.
- [ ] Edit the text, press Send.
- [ ] Say "yes" to a preview: it is only text until you press Send.
- [ ] Deny the permission: a message explains; typing still works.
- [ ] Voice input = Server: record, stop, check the text.
- [ ] Hinglish: "mujhe peanut allergy hai, kuch meetha dikhao". The note says peanut is avoided.
- [ ] Hindi setting: speak Hindi; check the transcript.
- [ ] Turn on "Read replies aloud"; listen to an English and a Hinglish reply; press Stop.
- [ ] A phone, if the app is reachable from it (microphones need HTTPS or localhost).

### Phrases to say (voice set to Hinglish)

For each, check the text in the box, press Send, then check the cart.

| Say | Expected |
|---|---|
| "Mujhe ek paneer roll chahiye" | a paneer roll is previewed, nothing ordered |
| "Ek chicken biryani add kar do" (non-veg account) | added and previewed |
| "Mujhe spicy food nahi chahiye" | no spicy dish chosen |
| "Order abhi place mat karna" | nothing ordered |
| "Haan, ab order confirm kar do" (after a preview) | the order is placed |
| "Mere ko egg allergy hai" | a note says egg is avoided |
| "Mujhe sirf options dikhao, add mat karna" | a list, empty cart |
| "Ek chicken biryani" on a vegetarian account | refused, nothing added or listed until you agree |

Also cancel a recording half-way (nothing is sent) and play two replies in a row (they must not overlap).

## Group order (two devices or two browser profiles)

Run automatically on 2026-12-23 with two isolated Edge contexts against a real server, including a restart in the middle; all steps passed. Not yet done by a person on two devices:


- [ ] Start a group, copy the link, join from the other window.
- [ ] Add dishes on both; each sees the other within a few seconds, with names.
- [ ] A guest with an allergy cannot add, or be shared, an unsafe dish.
- [ ] Close; the guest can no longer add.
- [ ] Preview and place; both see the status.

## Cart changes (by voice and by typing)

- [ ] "kam spicy wala kar do" replaces the dish: one line, same quantity, new preview.
- [ ] "make it three", "bring it down to two", "एक ही रहने दो" change only the quantity.
- [ ] "कार्ट खाली कर दो" empties the cart; "yes" afterwards orders nothing.
- [ ] After a preview, ask something unrelated, then say "yes": a new preview appears and nothing is ordered.
- [ ] After a preview, laugh or say "great": nothing is ordered.

## Suggestions

Run on 2026-12-23 against the live Open-Meteo service for Bengaluru, Delhi and Mumbai; a connection timeout during one run showed the fallback message. To repeat by hand:

- [ ] The panel shows the local time and, with the network on, a temperature credited to Open-Meteo.
- [ ] With `WEATHER_ENABLED=0` it says weather is unavailable and still suggests.
- [ ] Pressing Add puts that dish in the cart; opening the panel adds nothing.

## Ordering and safety

- [ ] "place order?" places nothing; "yes" to the fresh preview places it.
- [ ] "I eat eggs but no meat" blocks no egg dishes on a nonveg account.
- [ ] "show me dosas but don't add anything" leaves the cart empty.
